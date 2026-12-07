from .store import RepairStore


class RepairService:
    def __init__(self, store=None):
        self.store = store or RepairStore()

    def rules(self, project, service=None):
        config = self.store.get_project(project or '')
        if config is None or (config.services and service not in config.services):
            return []
        return config.business_rules

    def enqueue(self, record, *, connection=None):
        report = record.report
        project = record.labels.get('project', '')
        service = record.labels.get('service', '')
        if record.skipped or report is None or report.llm_skipped or report.truncated:
            return None
        if not (report.classification == 'defect' and report.confidence == 'high'
                and report.repair_recommended and report.evidence):
            return None
        config = self.store.get_project(project)
        if config is None or not config.enabled or (config.services and service not in config.services):
            return None
        return self.store.enqueue(config, record.fingerprint, record.title, report.model_dump(), service, connection=connection)

    def retry(self, job_id):
        job = self.store.get(job_id)
        remote_absent = False
        if job['status'] in ('needs_review','failed','cancelled') and job.get('commit_sha') and job.get('branch'):
            from .runner import Runner
            from .worker import branch_link
            from .models import RepairProject
            from .network import run_git_network
            config = RepairProject.model_validate(job['config'])
            current = self.store.get_project(job['project'])
            if current and current.repository == config.repository:
                config = config.model_copy(update={'credential_id':current.credential_id})
            result = run_git_network(Runner(timeout=10),['git','ls-remote','--heads',config.repository,
                                             'refs/heads/'+job['branch']],config,db_path=self.store.path).stdout.split()
            if result:
                if result[0] != job['commit_sha']:
                    raise ValueError('原远端分支已有不同提交，请人工核对，暂不能重试')
                return self.store.confirm_push(job_id, job['commit_sha'], branch_link(job['config']['repository'],job['branch']))
            remote_absent = True
        return self.store.retry(job_id, remote_absent=remote_absent)


def public_task(job):
    result = {key:value for key,value in job.items() if key != 'config' and not key.startswith('recheck_')}
    result['repository'] = job['config']['repository']
    result['base_branch'] = job['config']['base_branch']
    return result
