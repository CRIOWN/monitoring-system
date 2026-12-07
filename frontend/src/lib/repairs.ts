export const classifications: Record<string, string> = {
  business: '业务拒绝', defect: '代码缺陷', infrastructure: '依赖 / 环境故障', unknown: '证据不足',
};
export const repairStates: Record<string, string> = {
  queued: '排队中', preparing: '准备仓库', repairing: '修复中', testing: '测试中',
  pushing: '推送中', pushed: '已推送', failed: '失败', needs_review: '待确认', cancelled: '已取消',
};
export const classificationLabel = (value?: string) => value ? (classifications[value] || '未分类') : '未分类';
export const repairLabel = (value: string) => repairStates[value] || value;
export function safeBranchUrl(value: string): string {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password ? url.href : '';
  } catch { return ''; }
}
export function formatCommands(commands: string[][]): string {
  return commands.map(command => command.map(arg => /[\s"'\\]/.test(arg) ? JSON.stringify(arg) : arg).join(' ')).join('\n');
}
export function parseCommands(text: string): string[][] {
  return text.split(/\r?\n/).map(line => line.trim()).filter(Boolean).map(line => {
    const args: string[] = [];
    let value = '', quote = '', started = false;
    for (let i = 0; i < line.length; i++) {
      const char = line[i];
      if (quote) {
        if (char === '\\' && quote === '"' && ['"', '\\'].includes(line[i + 1])) value += line[++i];
        else if (char === quote) quote = '';
        else value += char;
      } else if (char === '"' || char === "'") { quote = char; started = true; }
      else if (/\s/.test(char)) {
        if (started) { args.push(value); value = ''; started = false; }
      } else {
        if (/[&|;<>]/.test(char)) throw new Error('每行只填写一条测试命令，不支持 &&、管道或重定向。');
        value += char; started = true;
      }
    }
    if (quote) throw new Error('测试命令的引号未闭合。');
    if (started) args.push(value);
    if (!args.length || args.some(arg => !arg)) throw new Error('测试命令参数不能为空。');
    return args;
  });
}
