from fastapi import APIRouter, HTTPException, Response
from pydantic import ValidationError

from .credentials import CredentialInput, CredentialStore
from .agents import AgentProfile, AgentStore
from .agent_checks import check_agent, smoke_agent


def validate(model,body):
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(422,detail=exc.errors(include_input=False,include_context=False)) from exc


def management_router():
    routes = APIRouter(prefix='/api/settings')

    @routes.get('/local-agents')
    def list_agents():
        store = AgentStore()
        with store.db.connect() as conn:
            default = conn.execute("SELECT value FROM repair_metadata WHERE key='default_agent'").fetchone()
        return {'items':store.list(),'default_id':default[0] if default else 'builtin-codex'}

    @routes.post('/local-agents')
    def save_agent(body: dict):
        try:
            return AgentStore().save(validate(AgentProfile,body))
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc

    @routes.post('/local-agents/discover')
    def discover_agents():
        return {'items':AgentStore().discover()}

    @routes.post('/local-agents/{identifier}/{action}')
    def agent_action(identifier: str,action: str):
        store = AgentStore()
        try:
            store.get(identifier)
            if action == 'check':
                return check_agent(store,identifier)
            if action == 'smoke':
                return smoke_agent(store,identifier)
            if action == 'default':
                store.validate_snapshot(store.snapshot(identifier),require_verified=True)
                store.set_default(identifier)
                return store.get(identifier)
            raise HTTPException(404,'不支持的 Agent 操作')
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc

    @routes.delete('/local-agents/{identifier}',status_code=204)
    def delete_agent(identifier: str):
        try:
            AgentStore().delete(identifier)
        except ValueError as exc:
            raise HTTPException(404,str(exc)) from exc
        return Response(status_code=204)

    @routes.get('/git-credentials')
    def list_credentials():
        return {'items':CredentialStore().list()}

    @routes.post('/git-credentials',status_code=201)
    def create_credential(body: dict):
        try:
            return CredentialStore().create(validate(CredentialInput,body))
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc

    @routes.delete('/git-credentials/{identifier}',status_code=204)
    def delete_credential(identifier: str):
        try:
            CredentialStore().delete(identifier)
        except ValueError as exc:
            raise HTTPException(404,str(exc)) from exc
        return Response(status_code=204)

    return routes
