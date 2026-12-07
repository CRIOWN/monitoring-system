const key = 'monitoring.management-token';
let inMemory = '';
export function managementToken(): string {
  try { return typeof sessionStorage === 'undefined' ? inMemory : sessionStorage.getItem(key) || inMemory; }
  catch { return inMemory; }
}
export function setManagementToken(token: string) {
  inMemory = token;
  try { if (typeof sessionStorage !== 'undefined') token ? sessionStorage.setItem(key, token) : sessionStorage.removeItem(key); }
  catch { /* The current tab can still use its in-memory token. */ }
}
