from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from .models import RepairProject
from .runner import RepairError, Runner, redact
from .service import RepairService, public_task
from .store import RepairStore
from .credentials import CredentialStore
from .agents import AgentStore
from .network import run_git_network


def parse_project(body):
    try:
        return RepairProject.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(422, detail=exc.errors(include_input=False, include_context=False)) from exc


def router(reanalyze):
    routes = APIRouter(prefix='/api')

    @routes.get('/settings/repairs')
    def projects():
        store = RepairStore()
        return {'items':store.list_projects(), 'worker':store.worker_state()}

    @routes.put('/settings/repairs')
    def save_project(body: dict):
        config = parse_project(body)
        try:
            if config.credential_id:
                CredentialStore().metadata(config.credential_id,config.repository)
            if config.agent_id or config.enabled:
                snapshot = AgentStore().snapshot(config.agent_id)
                if config.enabled:
                    AgentStore().validate_snapshot(snapshot,require_verified=True)
            return RepairStore().save_project(config)
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc

    @routes.post('/settings/repairs/check')
    def check_project(body: dict):
        config = parse_project(body)
        if not config.repository:
            raise HTTPException(400, '请先填写仓库地址')
        try:
            result = run_git_network(Runner(timeout=10),['git','ls-remote','--exit-code','--heads',config.repository,
                                             'refs/heads/'+config.base_branch],config)
            sha = result.stdout.split()[0] if result.stdout.split() else ''
            return {'ok':bool(sha), 'base_sha':sha, 'message':'仓库可读取，基准分支存在；实际推送权限在修复推送时验证。'}
        except (RepairError, OSError, ValueError) as exc:
            return {'ok':False, 'base_sha':'', 'message':redact(str(exc))}

    @routes.get('/repairs')
    def list_tasks(project: str='', fingerprint: str='', limit: int=100):
        if limit < 1 or limit > 200:
            raise HTTPException(400, 'limit 必须在 1–200 之间')
        store = RepairStore()
        return {'items':[public_task(task) for task in store.list_tasks(project,fingerprint,limit)], 'worker':store.worker_state()}

    @routes.get('/repairs/{job_id}')
    def get_task(job_id: str):
        try:
            return public_task(RepairStore().get(job_id))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @routes.post('/repairs/{job_id}/{action}')
    def task_action(job_id: str, action: str):
        store = RepairStore()
        try:
            store.get(job_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        try:
            if action == 'cancel':
                return public_task(store.cancel(job_id))
            if action == 'retry':
                return public_task(RepairService(store).retry(job_id))
            raise HTTPException(404, '不支持的操作')
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (RepairError, OSError) as exc:
            raise HTTPException(502, '远端状态无法确认，请稍后重试：'+redact(str(exc))) from exc

    @routes.post('/alerts/{fingerprint}/reanalyze')
    def reanalyze_alert(fingerprint: str):
        return reanalyze(fingerprint)

    return routes
