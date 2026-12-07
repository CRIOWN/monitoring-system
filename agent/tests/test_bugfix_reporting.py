from log_agent.repair.reporting import repair_branch, commit_message


def test_branch_and_commit_explain_real_evidence_and_changes():
    branch = repair_branch('a'*32)
    assert branch.startswith('bugfix/')
    assert branch.endswith('a'*16)
    message = commit_message({'id':'task-a','fingerprint':'fp','base_sha':'b'*40,'title':'Null pointer',
        'report':{'summary':'Null input crashes','suspected_cause':'Missing null check','evidence':['NullPointerException at A.java:4']},
        'agent_snapshot':{'name':'Cursor','version':'test-version'}},
        ['src/A.java','src/test/ATest.java'],[{'command':['mvn','test'],'exit_code':0}], 'Added null handling')
    for text in ['报错情况','分析原因','修改内容','验证结果','src/A.java','Missing null check','Cursor','mvn test']:
        assert text in message
