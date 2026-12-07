from datetime import datetime, timezone, timedelta


def repair_branch(identifier):
    date = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d')
    return 'bugfix/'+date+'-'+identifier[:16]


def _line(value,size=500):
    return ' '.join(str(value or '').split())[:size]


def commit_message(job,files,tests,agent_output=''):
    report = job.get('report') or {}
    agent = job.get('agent_snapshot') or {}
    title = _line(job.get('title') or report.get('summary') or '修复业务异常',72)
    lines = ['fix: '+title,'','报错情况：',_line(report.get('summary'),1000)]
    lines.extend('- '+_line(value,300) for value in (report.get('evidence') or [])[:5])
    lines += ['','分析原因：',_line(report.get('suspected_cause'),1000),'','修改内容：']
    lines.extend('- '+_line(name,300) for name in files)
    if agent_output:
        lines.append('修改说明：'+_line(agent_output,1500))
    lines += ['','验证结果：']
    lines.extend('- '+_line(' '.join(result['command']),500)+'；退出码 '+str(result['exit_code']) for result in tests)
    lines += ['','追踪信息：','任务：'+job['id'],'告警：'+_line(job.get('fingerprint')),
              '基准提交：'+job.get('base_sha',''),'Agent：'+_line(agent.get('name') or '系统 Codex')+' '+_line(agent.get('version',''))]
    return '\n'.join(lines)+'\n'
