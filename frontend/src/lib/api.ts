/**
 * Meridian API client.
 * All model calls go through the FastAPI backend, so no provider key ever
 * reaches the browser. On Vercel the backend is served from the same origin.
 */

import { pdfPageToBase64, extractPdfText } from './pdf';

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '');

// Vercel functions reject request bodies above 4.5 MB.
const MAX_UPLOAD_BYTES = 4 * 1024 * 1024;

export interface ExtractedField {
  value: string | number | boolean;
  confidence: number;
  category: string;
}

export interface AnomalyItem {
  type: 'warning' | 'error' | 'info';
  description: string;
  severity: 'low' | 'medium' | 'high';
}

export interface SpecificAnalysis {
  insights: string[];
  verification_status: 'verified' | 'partial' | 'suspicious' | 'failed';
  recommendations: string[];
}

export interface DocumentReport {
  document_type: string;
  document_subtype?: string;
  confidence: number;
  extracted_fields: Record<string, ExtractedField>;
  detected_entities: string[];
  anomalies: AnomalyItem[];
  document_specific_analysis: SpecificAnalysis;
  summary: string;
}

export interface AuditResult {
  content: string;
  report: DocumentReport;
  latency: number;
  pages: number;
  model: string;
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = typeof body?.detail === 'string' ? body.detail : `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

function postJSON<T>(path: string, payload: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/**
 * Resizes a base64 image to keep uploads under the hosting platform's request size limit.
 */
export async function resizeImage(base64: string, maxDim = 1024): Promise<string> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement('canvas');
      let width = img.width;
      let height = img.height;
      if (width > maxDim || height > maxDim) {
        if (width > height) {
          height = Math.round((height * maxDim) / width);
          width = maxDim;
        } else {
          width = Math.round((width * maxDim) / height);
          height = maxDim;
        }
      }
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      ctx?.drawImage(img, 0, 0, width, height);
      resolve(canvas.toDataURL('image/jpeg', 0.85).split(',')[1]);
    };
    img.onerror = () => resolve(base64);
    img.src = `data:image/jpeg;base64,${base64}`;
  });
}

function readAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (e) => resolve((e.target?.result as string).split(',')[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function jpegFile(base64: string, name: string): File {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  return new File([bytes], name, { type: 'image/jpeg' });
}

/**
 * Text PDFs are sent whole. Scanned or oversized PDFs are sent as an image of
 * their first page, and images are downscaled first.
 */
async function prepareUpload(file: File): Promise<File> {
  const isPdf = file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf');
  if (isPdf) {
    const text = await extractPdfText(file).catch(() => '');
    if (text.trim().length > 50 && file.size <= MAX_UPLOAD_BYTES) return file;
    return jpegFile(await resizeImage(await pdfPageToBase64(file, 1), 1600), `${file.name}.jpg`);
  }
  if (file.size <= MAX_UPLOAD_BYTES / 4) return file;
  return jpegFile(await resizeImage(await readAsBase64(file), 1600), `${file.name}.jpg`);
}

export async function auditDocument(file: File): Promise<AuditResult> {
  const formData = new FormData();
  formData.append('file', await prepareUpload(file));
  const data = await request<{
    report: DocumentReport;
    latency_ms: number;
    pages_analyzed: number;
    model_used: string;
  }>('/audit/document', { method: 'POST', body: formData });

  return {
    content: JSON.stringify(data.report),
    report: data.report,
    latency: data.latency_ms,
    pages: data.pages_analyzed,
    model: data.model_used,
  };
}

export async function transcribeAudio(audioBlob: Blob, lang: 'en' | 'ar' = 'en'): Promise<string> {
  const formData = new FormData();
  formData.append('file', new File([audioBlob], 'audio.webm', { type: 'audio/webm' }));
  formData.append('language', lang);
  const data = await request<{ text: string }>('/voice/transcribe', { method: 'POST', body: formData });
  return data.text;
}

export async function getIntelligentResponse(
  userText: string,
  context?: string,
  history?: { role: 'user' | 'assistant'; content: string }[],
  lang: 'en' | 'ar' = 'en'
): Promise<string> {
  const data = await postJSON<{ response: string }>('/voice/chat', {
    user_text: userText.slice(0, 4000),
    context,
    history: (history ?? []).map(({ role, content }) => ({ role, content })),
    language: lang,
  });
  return data.response;
}

export async function generateSuggestions(context: string, lang: 'en' | 'ar' = 'en'): Promise<string[]> {
  try {
    const { questions } = await postJSON<{ questions: string[] }>('/voice/suggestions', { context, language: lang });
    if (questions.length >= 2) return questions.slice(0, 4);
  } catch {
    // fallback below
  }

  return lang === 'ar'
    ? [
        'ما هي أهم مؤشرات الخطر المكتشفة في المستند؟',
        'هل تطابقت المبالغ والتواريخ مع المعايير المطلوبة؟',
        'ما هي أهم 3 توصيات يجب التحقق منها يدوياً؟',
        'ما هو ملخص حالة الاعتماد النهائي لهذا الملف؟'
      ]
    : [
        'What are the highest-severity anomalies detected in this file?',
        'Are all declared entities and figures verified and consistent?',
        'What critical points require manual human verification?',
        'What is the final audit recommendation for this document?'
      ];
}
