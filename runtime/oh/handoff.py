"""Bounded evidence packets, never agent prompts or mandatory prose schemas."""
from .system import Path
from .storage import Refused, atomic_json, digest, read_json
VERSION=4
READINESS_LISTS=('requirements','rules','surfaces','proof','self_review','family_closure','verification','repairs','limits')
DISPOSITIONS=('fixed','routed','accepted','dismissed','still-open','disputed')


def family_fields(value):
    """Optional Markdown quoting does not change inline Family/Relation labels."""
    import re
    parts=re.split(r'\s+(?:\*\*)?Relation(?:\*\*)?\s*:\s*',value,maxsplit=1,flags=re.I)
    if len(parts)==1:return {'family':value.strip('`')}
    def plain(text):return text.strip().rstrip('.;').strip('`').rstrip('.;')
    return {'family':plain(parts[0]),'relation':plain(parts[1])}


def family_identity(finding):
    """Read historical inline metadata without changing its original evidence."""
    if isinstance(finding.get('family_id'),str):return finding['family_id']
    family=finding.get('family')
    return family_fields(family if isinstance(family,str) and family else finding['description'])['family']


def report_reference(attempt, *, verify=True):
    if not attempt or not attempt.get('evidence'):return None
    ref=(attempt.get('normalized_report') or attempt['report_ref'] if attempt.get('source_ref') else
         (attempt.get('late_report') if not attempt.get('late_source') else None) or attempt.get('normalized_report') or {'path':str(Path(attempt['evidence'])/'result.json')})
    if verify and ref.get('hash'):
        try:value=read_json(ref['path'])
        except FileNotFoundError:raise Refused('The retained report is missing; restore its original evidence before continuing.') from None
        if digest(value)!=ref['hash']:raise Refused('The retained report changed; restore its original evidence before continuing.')
    return ref


def report(attempt):
    if not attempt or not attempt.get('evidence'):return {}
    try:
        ref=report_reference(attempt);value=read_json(ref['path'])
        if ref.get('hash') and digest(value)!=ref['hash']:raise Refused('The normalized handoff changed; preserve the original evidence.')
        value=value.get('structured',value)
    except FileNotFoundError:return {}  # a terminated host may have saved no final report
    return value if isinstance(value, dict) else {}

def context_report(attempt):
    """Prior reports inform a new agent; unavailable archives are not a gate."""
    ref=report_reference(attempt,verify=False)
    if not ref:return {},None
    try:
        value=read_json(ref['path'])
        if ref.get('hash') and digest(value)!=ref['hash']:raise Refused('Changed report')
        return value.get('structured',value),ref|{'hash':ref.get('hash') or digest(value),'available':True,'status':'available'}
    except FileNotFoundError:status='unavailable'
    except (Refused,ValueError,TypeError,AttributeError):status='changed'
    return {},ref|{'available':False,'status':status}


def confirms_repairs(state, attempt):
    """Only valid independent evidence closes earlier in-scope findings."""
    if attempt.get('finished') is False or attempt.get('superseded'):return False
    if attempt.get('report_issues') or attempt.get('review_fragments'):return False
    findings=attempt.get('findings',[])
    if attempt.get('outcome')=='clean':return not findings
    if attempt.get('outcome')!='needs_resolution' or not findings or {f['severity'] for f in findings}!={'scope'}:return False
    if not attempt.get('git_tree') or not attempt.get('head'):return False
    from .publication import validate_evidence
    try:
        validate_evidence({'schema':1,'attempts':[attempt],'review':attempt['id'],
            'git_tree':attempt.get('git_tree'),'parent':attempt.get('head'),
            'resolutions':state.get('resolutions',{}),'scope':state.get('scope_records',{}),'scope_policy':'retained-followups'})
    except Refused:return False
    return True


def confirms_blocker_repairs(attempt,subject=None):
    """A valid nonblocking review closes blockers; concern acceptance is separate."""
    if not attempt.get('finished') or attempt.get('superseded') or attempt.get('report_issues') or attempt.get('review_fragments'):return False
    if not attempt.get('git_tree') or not attempt.get('head'):return False
    if subject and any(attempt.get(k)!=subject.get(k) for k in ('head','tree','git_tree','artifacts')):return False
    findings=attempt.get('findings',[])
    return (attempt.get('outcome')=='clean' and not findings or attempt.get('outcome')=='needs_resolution'
            and bool(findings) and all(f['severity'] in ('concern','scope') for f in findings))

def finding_index(state, task, *, subject=None):
    """Distinct cases and original locators, with later review evidence and labelled author claims."""
    families = {}
    incomplete = []
    history = [a for a in state['attempts'] if a['task'] == task and a.get('purpose','workflow')=='workflow']
    latest_review=next((a for a in reversed(history) if a['role']=='review' and a.get('finished') is not False and not a.get('superseded')),None)
    candidate=state.get('candidate',{})
    subject=subject or (candidate if candidate.get('task')==task else latest_review)
    author = next((a for a in reversed(history) if a['role'] in ('implementation','analysis') and a.get('finished')), None)
    readiness = context_report(author)[0].get('readiness') or {}
    items = readiness.get('prior_findings', []) if isinstance(readiness,dict) else []
    claims = {c['id']:c for c in items if isinstance(c,dict) and set(c)=={'id','disposition','proof'}
              and all(isinstance(v,str) for v in c.values())} if isinstance(items,list) else {}
    for position, attempt in enumerate(history):
        if attempt['task'] != task or attempt['role'] != 'review':continue
        # A live reviewer has not returned evidence yet. It is not a failed handoff.
        if attempt.get('finished') is False:continue
        if attempt.get('outcome') not in ('clean','blocking','needs_resolution') or attempt.get('report_issues') or attempt.get('review_fragments'):
            path=Path(attempt['evidence'])/'result.json' if attempt.get('evidence') else None
            incomplete.append({'attempt':attempt['id'],'outcome':attempt.get('outcome','unfinished'),
                'report':str(path) if path and path.is_file() else None,
                'issues':attempt.get('report_issues',[]),'fragments':attempt.get('review_fragments',[]),
                'note':('Historical incomplete evidence; a later valid review is recorded for this task.'
                        if any(a['role']=='review' and confirms_repairs(state,a) for a in history[position+1:]) else
                        'Inspect retained incomplete evidence. A later reviewer must address it explicitly before claiming clean.')})
        resolution = state.get('resolutions', {}).get(attempt['id'], {})
        scope = state.get('scope_records', {}).get(attempt['id'], {})
        for number, finding in enumerate(attempt.get('findings', []), 1):
            number=attempt.get('finding_positions',list(range(1,len(attempt['findings'])+1)))[number-1]
            key = (family_identity(finding), finding['severity'])
            group = families.setdefault(key, {'family': key[0], 'severity': key[1], 'cases': [], 'occurrences': []})
            disposition = 'still-open'
            choice = resolution.get('choice', '')
            if finding['severity'] == 'concern' and choice.startswith('accept concerns'):disposition = 'accepted'
            if finding['severity'] == 'scope':
                if scope.get('action') in ('route', 'noted') or 'route scope' in choice:disposition = 'routed'
                if scope.get('action') == 'dismiss' or 'dismiss scope' in choice:disposition = 'dismissed'
            case = {k: v for k, v in finding.items() if k not in ('severity', 'family', 'family_id', 'relation')}
            case_id = digest(case)[:16]
            if not any(c['case_key'] == case_id for c in group['cases']):group['cases'].append({'case_key': case_id} | case)
            occurrence = {'id': f"{attempt['id']}#{number}", 'disposition': disposition,
                'case_key': case_id,
                'review': str(Path(attempt['evidence'])/'result.json') if attempt.get('evidence') else '',
                'tree': attempt.get('git_tree') or attempt.get('tree'),
                'decision': choice, 'scope_action': scope.get('action')}
            source=attempt.get('finding_sources',{}).get(str(number))
            historical=bool(source) or number in attempt.get('historical_positions',[])
            if source:
                ref=source['report'];occurrence.update(review=ref['path'],report=ref,original_position=source['position'],historical=True)
                try:
                    from .retention import read
                    read(ref);occurrence['source_status']='verified'
                except FileNotFoundError:occurrence['source_status']='unavailable'
                except (Refused,ValueError):occurrence['source_status']='changed'
                if finding['severity']=='concern':occurrence['note']='Historical observation; current review decisions do not accept or dismiss this occurrence.'
            # A later valid review closes earlier in-scope findings. An author claim alone cannot.
            clean=latest_review if latest_review in history[position+1:] and (
                confirms_blocker_repairs(latest_review,subject) if finding['severity']=='blocking' else
                confirms_repairs(state,latest_review) and (not subject or all(latest_review.get(k)==subject.get(k) for k in ('head','tree','git_tree','artifacts')))) else None
            if disposition=='still-open' and finding['severity']!='scope' and clean and not (historical and finding['severity']=='concern'):
                occurrence.update(disposition='fixed', reviewed_by=clean['id'],
                    resolution_evidence=str(Path(clean['evidence'])/'result.json') if clean.get('evidence') else '')
            if claim:=claims.get(occurrence['id']):
                occurrence['author_claim']={k:claim[k] for k in ('disposition','proof')} | {
                    'attempt':author['id'], 'evidence':str(Path(author['evidence'])/'result.json')}
            group['occurrences'].append(occurrence)
    from .retention import diagnostic_index
    return {'schema': VERSION, 'task': task, 'families': list(families.values()), 'incomplete_reviews': incomplete,
            'diagnostics':diagnostic_index(state,task)}

def finding_ids(index):
    return {item['id'] for family in index['families'] for item in family['occurrences']}

def supplementary_evidence(references):
    """Label historical references at admission without freezing their source files."""
    import hashlib
    result=[]
    for reference in references:
        statuses={}
        for name,expected in reference['files'].items():
            path=Path(name)
            try:
                statuses[name]=('unchanged' if hashlib.sha256(path.read_bytes()).hexdigest()==expected
                                else 'changed') if path.is_file() and not path.is_symlink() else 'unavailable'
            except OSError:statuses[name]='unavailable'
        result.append(reference|{'file_status':statuses})
    return result

def prepare(state, task, role, directory, admission, feedback=''):
    """An immutable projection of native facts and the latest author's explicitly labelled claims."""
    directory = Path(directory)
    index = finding_index(state, task['id'],subject=admission)
    index_path = directory/'finding-index.json'
    atomic_json(index_path, index, immutable=True)
    authors = [a for a in state['attempts'] if a['task'] == task['id'] and
               a['role'] in ('implementation', 'analysis') and a.get('finished') and a.get('evidence')]
    author = authors[-1] if authors else None
    value,author_ref = context_report(author)
    current = None
    if author:
        current = {'attempt': author['id'], 'outcome': author.get('outcome'), 'superseded':bool(author.get('superseded')),
            'summary': value.get('summary') or author.get('summary', ''),
            'readiness': value.get('readiness'), 'report': author_ref,
            'authority': 'Historical author report, never approval or proof of completion. Recheck reported execution failures in the current environment.'}
    verification = state.get('verification', {}).get(task['id'])
    # Full command logs stay with their native check receipt, outside the mandatory context.
    if verification:
        verification = {k: v for k, v in verification.items() if k != 'checks'} | {
            'checks': [{k: c[k] for k in ('name', 'command', 'returncode', 'cancellation', 'unavailable', 'duration_ms', 'reused', 'logs') if k in c}
                       for c in verification['checks']]}
    selected_reports={(a['id'],a.get('report_ref',{}).get('hash')) for a in state['attempts']
                      if a.get('outcome') in ('reported','assessed','clean','blocking','needs_resolution')}
    supplementary=[e for e in state.get('supplementary',[])
                   if not e.get('report_hash') or (e.get('attempt'),e['report_hash']) not in selected_reports]
    packet = {'purpose':admission.get('purpose','workflow'),'schema': VERSION, 'run': state['id'], 'task': task,
        'subject': {k: admission.get(k) for k in ('head', 'tree', 'git_tree', 'config_hash')},
        'role': role, 'current_work': current, 'remaining_work': feedback,
        'verification': verification,
        'findings': {'path': str(index_path), 'hash': digest(index)},
        'scope_snapshot':{'path':str(directory.parent.parent/'scope'/'scope.json'),'hash':digest(state['scope_snapshot'])} if state.get('scope_snapshot') else None,
        'accepted_scope':{'path':str(directory.parent.parent/'scope'/'accepted.md')} if state.get('accepted_scope') else None,
        'approved_repairs':[repair for task_id,repairs in state.get('approved_repairs',{}).items()
                            if task_id==task['id'] or role=='review' and task_id in state['done'] for repair in repairs],
        'proposal_decisions':state.get('proposal_answers',[]),
        'supplementary_evidence':supplementary_evidence(supplementary),
        'supplementary_evidence_policy':'Historical diagnostics, not current verification or authority. File status is observed at admission. Changed or unavailable references do not block authorized repairs; inspect current inputs when relevant and use current candidate checks and independent review for completion.',
        'completed_tasks':[{'id':t['id'],'title':t['title']} for t in state['tasks'] if t['id'] in state['done']],
        'standalone_subject':state.get('standalone_subject'),
        'standalone_artifact':state.get('standalone_artifact'),
        'history': str(directory.parent.parent),
        'history_policy': 'Read the current packet, complete finding index and full current_review report before repairing findings. Consult older reports for unresolved questions; do not replay prior author reports or transcripts.'}
    from .cancellation import command_line, command_prefix, shell_line
    import os, shlex
    prefix=command_prefix(admission['root'],admission['id'])[:-3]
    powershell=os.name=='nt' and state['host']=='codex'
    packet['native_commands']={
        'example':command_line(admission['root'],admission['id'],['executable','argument']),
        'powershell_example':command_line(admission['root'],admission['id'],['executable','argument'],windows=True),
        'helper_prefix':('& '+' '.join("'"+v.replace("'","''")+"'" for v in prefix)) if powershell else shlex.join(prefix),
        'admission':shell_line(prefix+['admission',str(directory)],windows=powershell),
        'verify':shell_line(prefix+['verify','--attempt',admission['id']],windows=powershell),
        'instruction':'Use the native shell tool and native permission mechanism. OH helpers write private coordination state even during read-only work. '
            'If that state is outside the sandbox writable roots, request native permission for the unchanged command on its first invocation, including admission; '
            'do not probe sandbox access first. Recover an unexpected sandbox-access error within the same attempt. '
            'Never retry an explicit permission refusal, Stop, revoked attempt or exit 130. '
            'Run shell commands through owned-command. '
            'In Codex, call command_format with this attempt ID and the executable/argument array; run its returned '
            'command directly in the corresponding native shell without retyping it. '
            'Recover a format error or missed hook reservation in this attempt before returning. '
            'Supply the actual executable and argument array. Choose the example for the shell actually in use: '
            'example is POSIX/Bash; powershell_example is PowerShell. Include an explicit shell for shell syntax. '
            'The helper defaults below use '+('PowerShell' if powershell else 'Bash')+'. For another shell, '
            'take the quoted prefix from its example and replace owned-command and its arguments with the helper and its arguments. '
            'For simple PowerShell helpers, quote every argument and finish with ; exit $LASTEXITCODE. '
            'For JSON, empty arguments or embedded quotes, use the literal Start-Process form shown in powershell_example: '
            'one Windows-quoted ArgumentList string, -NoNewWindow -Wait -PassThru -ErrorAction Stop and its ExitCode. '
            'Use focused OH helpers directly (Codex MCP is preferred). For shell verification use the verify '
            'invocation here; its --attempt binding prevents delayed checks from running against replacement work. Native Stop revokes this attempt; '
            'exit 130 is cancellation, never a passing check or a reason to retry this worker.'}
    latest=next((a for a in reversed(state['attempts']) if a['task']==task['id'] and a['role']=='review' and a.get('finished') and a.get('evidence')),None)
    if latest:
        _,ref=context_report(latest)
        packet['current_review']={'attempt':latest['id'],'outcome':latest.get('outcome'),
            'report':ref,
            'instruction':'Read available receipt details before deciding repairs. If unavailable, investigate the retained findings against current code; missing optional history is not a readiness gate. Judge claims against the approved scope and concrete behavior; do not implement suggestions blindly.'}
    if not state.get('standalone_subject'):
        approval=directory.parent.parent/'scope'/'approval.json'
        if approval.is_file():packet['human_scope_approval']={'path':str(approval)}
        else:
            original=directory.parent.parent/'000001.json'
            if original.is_file():packet['original_scope_provenance']={'path':str(original),
                'authority':'Original run provenance; not a newly accepted native scope.'}
    if state.get('repair_source'):packet['repair_source']=state['repair_source']
    if state.get('retained_work'):
        packet['retained_work']={'runs':state['retained_work'],
            'note':'Historical scopes and findings remain unchanged. Reconcile any relevant included work; selection does not resolve findings or fabricate completion.'}
    original=admission.get('included_original_work')
    if original is None and not state['summaries']:original=state.get('pr_target') or state.get('original_work')
    if original:
        packet['included_original_work']={k:original[k] for k in ('url','head','review_base','covers') if k in original}
    if state.get('plans'):
        packet['planning'] = state['plans']
        packet['human_refinements'] = [{'source': a['source'], 'feedback': a['feedback']}
            for a in state.get('proposal_answers', []) if a['choice'] == 'refine']
    limit=state['config']['context']['handoff_chars']
    from .storage import encode
    if len(encode(packet))>limit:
        original=packet;details=directory/'task-details.json'
        atomic_json(details,original,immutable=True)
        packet={'schema':VERSION,'purpose':admission.get('purpose','workflow'),'run':state['id'],'role':role,
                'task':{'id':task['id'],'title':task['title'][:160]},
                'details':{'path':'task-details.json','hash':digest(original)},
                'findings':{'path':'finding-index.json','hash':digest(index)}}
    if len(encode(packet))>limit:
        raise Refused('The task title and immutable references exceed the configured context bound; increase context.handoff_chars before admission')
    packet_path = directory/'task-context.json'
    atomic_json(packet_path, packet, immutable=True)
    return {'path': str(packet_path), 'hash': digest(packet)}, index
