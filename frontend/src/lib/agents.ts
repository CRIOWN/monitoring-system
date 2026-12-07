import type { LocalAgent, AgentProfile } from '../api/types';
export const agentKinds = { codex: 'Codex', cursor: 'Cursor', zcode: 'ZCode', claude: 'Claude Code', opencode: 'OpenCode', custom: '自定义 CLI' };
export const agentStatus = (status?: string) => ({ unchecked: '待检查', version_ok: '版本已检查', verified: '试跑已通过', needs_setup: '需要配置', legacy: '系统兼容执行器' }[status || ''] || '待检查');
export function agentPayload(source: AgentProfile | LocalAgent): AgentProfile {
  const { id, name, kind, program, model, args, enabled } = source;
  return { id, name, kind, program, model, args: [...args], enabled };
}
