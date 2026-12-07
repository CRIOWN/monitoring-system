from .credentials import CredentialStore
from .git_auth import GitAuth


def run_git_network(runner,args,config,*,db_path=None,cwd=None):
    identifier = getattr(config,'credential_id','')
    if not identifier:
        return runner.run(args,cwd=cwd)
    vault = CredentialStore(db_path)
    metadata = vault.metadata(identifier,config.repository)
    runner.masker = vault.masker(identifier)
    # Use the canonical, exact scoped URL; do not follow redirects or use unrelated cached accounts.
    command = [metadata['repository'] if value == config.repository else value for value in args]
    with GitAuth(vault).environment(identifier,config.repository) as env:
        return runner.run(command,cwd=cwd,env=env)
