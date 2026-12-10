import axios from 'axios';

let inMemoryToken: string | null = null;

export function setApiAuthToken(token: string | null) {
  inMemoryToken = token;
}

export function getApiAuthToken(): string | null {
  return inMemoryToken;
}

export const api = axios.create({
  baseURL: '/api',
  timeout: 120000,
});

api.interceptors.request.use((config) => {
  if (inMemoryToken) {
    config.headers.Authorization = `Bearer ${inMemoryToken}`;
  }
  return config;
});
