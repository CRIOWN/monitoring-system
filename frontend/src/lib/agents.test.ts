import { expect, it } from 'vitest';
import { agentPayload, agentStatus } from './agents';
it('does not let editable agent data submit forged health status', () => {
  const input = { id: 'a', name: 'A', kind: 'custom' as const, program: '/bin/tool', model: '', args: [], enabled: true, status: 'verified', revision: 'hash', version: '1' };
  expect(agentPayload(input)).not.toHaveProperty('status');
  expect(agentPayload(input)).not.toHaveProperty('revision');
  expect(agentStatus('version_ok')).toBe('版本已检查');
});
