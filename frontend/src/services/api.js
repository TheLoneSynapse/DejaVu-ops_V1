import axios from 'axios';

// Production (Vercel + API on Railway): set VITE_API_BASE_URL to the backend origin, e.g. https://xxx.up.railway.app
// Local dev: omit it and use Vite proxy → /api
const apiOrigin = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

// Runtime-only session token (in memory only; never hardcoded and never read from VITE_* env vars).
let runtimeApiToken = '';
const statusListeners = new Set();

export function setApiToken(token) {
  runtimeApiToken = typeof token === 'string' ? token.trim() : '';
}

export function getApiToken() {
  return runtimeApiToken;
}

export function onApiStatusIssue(listener) {
  statusListeners.add(listener);
  return () => statusListeners.delete(listener);
}

const api = axios.create({
  baseURL: apiOrigin ? `${apiOrigin}/api` : '/api',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
});

api.interceptors.request.use((config) => {
  if (runtimeApiToken) {
    config.headers = config.headers || {};
    if (!config.headers.Authorization) {
      config.headers.Authorization = `Bearer ${runtimeApiToken}`;
    }
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    if (status === 401 || status === 403 || status === 503) {
      const detail = error?.response?.data?.detail || (
        status === 401
          ? 'Authentication required'
          : status === 403
            ? 'Access forbidden'
            : 'Service unavailable'
      );
      statusListeners.forEach((cb) => {
        try { cb({ status, detail }); } catch { /* ignore listener errors */ }
      });
    }
    return Promise.reject(error);
  },
);

export const incidentService = {
  create: async (data) => (await api.post('/incidents/', data)).data,
  list: async (status = null) => (await api.get('/incidents/', { params: status ? { status } : {} })).data,
  get: async (id) => (await api.get(`/incidents/${id}`)).data,
  update: async (id, data) => (await api.patch(`/incidents/${id}`, data)).data,
  resolve: async (id) => (await api.post(`/incidents/${id}/resolve`)).data,
  delete: async (id) => (await api.delete(`/incidents/${id}`)).data,
};

export const eventService = {
  createText: async (incidentId, content, source = 'slack', actor = null) => {
    const payload = { incident_id: incidentId, content, source };
    if (actor) payload.actor = actor;
    return (await api.post('/events/text', payload)).data;
  },
  createImage: async (incidentId, imageFile, source = 'screen', actor = null) => {
    const formData = new FormData();
    formData.append('incident_id', incidentId);
    formData.append('image', imageFile);
    formData.append('source', source);
    if (actor) formData.append('actor', actor);
    return (await api.post('/events/image', formData, { headers: { 'Content-Type': 'multipart/form-data' } })).data;
  },
  getByIncident: async (incidentId, type = null) => {
    return (await api.get(`/events/incident/${incidentId}`, { params: type ? { event_type: type } : {} })).data;
  },
  getAnalysis: async (incidentId) => {
    return (await api.get(`/events/incident/${incidentId}/analysis`)).data;
  },
};

export const postmortemService = {
  generate: async (incidentId) => (await api.post(`/postmortems/generate/${incidentId}`)).data,
  get: async (incidentId) => (await api.get(`/postmortems/incident/${incidentId}`)).data,
  exportMarkdown: async (incidentId) => (await api.get(`/postmortems/incident/${incidentId}/markdown`, { responseType: 'text' })).data,
};

export const predictionService = {
  getByIncident: async (incidentId) => (await api.get(`/predictions/incident/${incidentId}`)).data,
  getAccuracy: async (incidentId) => (await api.get(`/predictions/incident/${incidentId}/accuracy`)).data,
  generate: async (incidentId) => (await api.post(`/predictions/generate/${incidentId}`)).data,
  updateOutcome: async (predictionId, outcome, actualTime = null) => {
    const params = new URLSearchParams({ outcome });
    if (actualTime !== null) params.append('actual_time_to_failure_minutes', actualTime);
    return (await api.post(`/predictions/${predictionId}/outcome?${params.toString()}`)).data;
  },
};

export const guardrailService = {
  rules: async () => (await api.get('/guardrails/rules')).data,
  rule: async (ruleId, version = null, source = null) =>
    (await api.get(`/guardrails/rules/${ruleId}`, {
      params: { ...(version ? { version } : {}), ...(source ? { source } : {}) },
    })).data,
  demoIncident: async () => (await api.get('/guardrails/incidents/demo')).data,
  incident: async (incidentId) => (await api.get(`/guardrails/incidents/${incidentId}`)).data,
  integration: async () => (await api.get('/guardrails/integration')).data,
  draft: async (payload) => (await api.post('/guardrails/rules/draft', payload)).data,
  saveDraft: async (payload) => (await api.post('/guardrails/rules/drafts', payload)).data,
  adopt: async (payload) => (await api.post('/guardrails/rules/adopt', payload)).data,
  extract: async (payload) => (await api.post('/guardrails/extract', payload)).data,
  evaluate: async (payload) => (await api.post('/guardrails/evaluate', payload)).data,
};

export const demoService = {
  seed: async () => (await api.post('/demo/seed')).data,
  seedWarnings: async () => (await api.post('/demo/seed-warnings')).data,
  replay: async () => (await api.post('/demo/replay')).data,
  dejavuScenario: async () => (await api.post('/demo/dejavu-scenario')).data,
};

export const experienceService = {
  list: async (params = {}) => (await api.get('/experiences', { params })).data,
  get: async (id) => (await api.get(`/experiences/${id}`)).data,
  search: async (q, roles = null, limit = 10) =>
    (await api.get('/experiences/search', { params: { q, roles, limit } })).data,
  create: async (data) => (await api.post('/experiences', data)).data,
  update: async (id, data) => (await api.put(`/experiences/${id}`, data)).data,
  delete: async (id) => (await api.delete(`/experiences/${id}`)).data,
  export: async (id) => (await api.get(`/experiences/${id}/export`)).data,
  exportSelected: async (experienceIds) =>
    (await api.post('/experiences/export-selected', { experience_ids: experienceIds })).data,
  importPreview: async (experiences) =>
    (await api.post('/experiences/import/preview', { experiences })).data,
  importConfirm: async (data) => (await api.post('/experiences/import/confirm', data)).data,
  draftRule: async (experienceId, payload) =>
    (await api.post(`/experiences/${experienceId}/draft-rule`, payload)).data,
  relevant: async (symptoms, roles = null) =>
    (await api.get('/experiences/relevant', { params: { symptoms, roles } })).data,
  demo: async () => (await api.get('/experiences/demo')).data,
  categories: async () => (await api.get('/experiences/categories')).data,
};

export default api;

export const advisorService = {
  review: async (id) => (await api.get(`/experiences/${id}/review`)).data,
  saveReview: async (id, data, key) => (await api.put(`/experiences/${id}/review`, data,
    { headers: { 'X-Experience-Review-Key': key } })).data,
  context: async (id) => (await api.get(`/experiences/advisor/incidents/${id}/context`)).data,
  saveContext: async (id, data) => (await api.put(`/experiences/advisor/incidents/${id}/context`, data)).data,
  warnings: async (id) => (await api.get(`/experiences/advisor/incidents/${id}/warnings`)).data,
  feedback: async (id, value) => (await api.post(`/experiences/advisor/warnings/${id}/feedback`, { value })).data,
};

export const hindsightService = {
  status: async () => (await api.get('/hindsight/status')).data,
  retain: async (payload) => (await api.post('/hindsight/retain', payload)).data,
  recall: async (payload) => (await api.post('/hindsight/recall', payload)).data,
  reflect: async (payload) => (await api.post('/hindsight/reflect', payload)).data,
};

export const intelligenceService = {
  submit: async (record, token) => (await api.post('/intelligence/memory', record, {
    headers: { 'X-Admin-Token': token },
  })).data,
  verify: async (id, review, token) => (await api.post(
    `/intelligence/memory/${encodeURIComponent(id)}/verify`, review,
    { headers: { 'X-Experience-Review-Key': token } },
  )).data,
  retrieve: async (query) => (await api.post('/intelligence/retrieve', query)).data,
  feedback: async (vote) => (await api.post('/intelligence/feedback', vote)).data,
  propose: async (data) => (await api.post('/intelligence/propose-guardrail', data)).data,
};
