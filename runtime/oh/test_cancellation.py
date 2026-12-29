import json
from datetime import datetime, timedelta
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from . import authority, cancellation, native
from .authority import coordinator as native_coordinator
from .storage import Refused, identifier, now, read_json
from .test_fixtures_workflow import NativeFixture, configure
from .workflow import load_run


class CancellationTest(NativeFixture, unittest.TestCase):
    def test_claude_authority_bindings_use_native_permission_prompt_in_auto_mode(self):
        launcher=(Path(self.temp.name)/'build/claude/plugins/o-harness/scripts/oh').as_posix()
        locator=json.dumps({'host':'claude','session':'s','transcript_path':str(Path(self.temp.name)/'stop.jsonl')})
        command=f'O={launcher}; $O --root "$PWD" decision stop {shlex.quote(locator)}'
        scope_command=shlex.join([launcher,'--root',str(self.root),'scope','prepare',
                                  str(Path(self.temp.name)/'manifest.json'),'--workflow','design',
                                  '--human',str(Path(self.temp.name)/'human.json')])
        review_command=shlex.join([launcher,'--root',str(self.root),'review',
                                   '--human',locator])
        payload={'hook_event_name':'PreToolUse','session_id':'s','turn_id':'stop-turn',
                 'tool_name':'Bash','tool_use_id':'stop-command','tool_input':{'command':command}}
        with patch.dict(os.environ,{'OH_NATIVE_CONTROL_LAUNCHER':launcher}):
            self.assertEqual(cancellation._claude_permission_binding(self.root,scope_command,'s'),'scope preparation',scope_command)
            self.assertFalse(cancellation._path(self.root).exists())
            first=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':scope_command}})
            self.assertEqual(first['hookSpecificOutput']['permissionDecision'],'ask',first)
            review_first=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':review_command}})
            self.assertEqual(review_first['hookSpecificOutput']['permissionDecision'],'ask',review_first)
            alias=f'OH={launcher}; R={self.root}; $OH --root $R review --human {shlex.quote(locator)}'
            alias_result=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':alias}})
            self.assertEqual(alias_result['hookSpecificOutput']['permissionDecision'],'deny',alias_result)
            with patch('oh.cancellation._path',side_effect=Refused('checkout not registered')):
                unregistered=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':scope_command}})
            self.assertEqual(unregistered['hookSpecificOutput']['permissionDecision'],'ask',unregistered)
            scope=native.prepare_scope(self.root,{'tasks':self.tasks[:1]})
            native.approve_scope(self.root,scope['scope_id'],self.human(host='claude'))
            journal,_=load_run(self.root)
            before=journal.records()
            result=cancellation.hook(self.root,'claude',payload)
            self.assertEqual(result['hookSpecificOutput']['permissionDecision'],'ask')
            scoped=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':scope_command}})
            self.assertEqual(scoped['hookSpecificOutput']['permissionDecision'],'ask',scoped)
            self.assertEqual(journal.records(),before)
            for other in (command+'; echo extra',command.replace('"session": "s"','"session": "other"'),
                          'echo decision stop',command.replace(launcher,launcher+'-other')):
                self.assertEqual(cancellation.hook(self.root,'claude',payload|{
                    'tool_input':{'command':other}}),{})
            self.assertEqual(cancellation.hook(self.root,'codex',payload),{})
            compound=cancellation.hook(self.root,'claude',payload|{
                'tool_input':{'command':'echo preparing; '+scope_command}})
            self.assertEqual(compound['hookSpecificOutput']['permissionDecision'],'deny')
            appended=cancellation.hook(self.root,'claude',payload|{
                'tool_input':{'command':scope_command+'; echo extra'}})
            self.assertEqual(appended['hookSpecificOutput']['permissionDecision'],'deny')
            for unsafe in (scope_command+'\necho extra',
                           scope_command+' "$(echo extra >&2; echo manifest.json)"',
                           scope_command+' > /tmp/output',
                           scope_command+' `echo manifest.json`',
                           review_command+'; echo extra'):
                rejected=cancellation.hook(self.root,'claude',payload|{'tool_input':{'command':unsafe}})
                self.assertEqual(rejected['hookSpecificOutput']['permissionDecision'],'deny',unsafe)
        from .installation import build
        plugin=Path(self.temp.name)/'plugin'/'o-harness'
        build(plugin,'claude')
        installed=subprocess.run([sys.executable,'-I',str(plugin/'core/oh'),'setup','--development'],
                                 capture_output=True,text=True)
        self.assertEqual(installed.returncode,0,installed.stderr)
        packaged=(plugin/'scripts/oh').as_posix()
        packaged_command=command.replace(launcher,packaged)
        wrapped=subprocess.run([sys.executable,'-I',str(plugin/'scripts/native-control.py'),'claude'],
                               input=json.dumps(payload|{'cwd':str(self.root),'tool_input':{'command':packaged_command}}),
                               capture_output=True,text=True)
        self.assertEqual(wrapped.returncode,0,wrapped.stderr)
        self.assertEqual(json.loads(wrapped.stdout)['hookSpecificOutput']['permissionDecision'],'ask')
        wrapped_scope=subprocess.run([sys.executable,'-I',str(plugin/'scripts/native-control.py'),'claude'],
                                     input=json.dumps(payload|{'cwd':str(self.root),'tool_input':{
                                         'command':scope_command.replace(launcher,packaged)}}),
                                     capture_output=True,text=True)
        self.assertEqual(wrapped_scope.returncode,0,wrapped_scope.stderr)
        self.assertEqual(json.loads(wrapped_scope.stdout)['hookSpecificOutput']['permissionDecision'],'ask')

    def test_delivered_claude_stop_preserves_work_and_is_replayable(self):
        home=Path(self.temp.name)/'host'
        path=home/'.claude/projects/p/s.jsonl';path.parent.mkdir(parents=True)
        self.parent_path=path;path.write_text('',newline='\n')
        prepared=native.prepare_scope(self.root,{'tasks':self.tasks[:1]})
        native.approve_scope(self.root,prepared['scope_id'],self.human(host='claude'))
        admitted=native.admit(self.root,'assessment')
        native.bind(self.root,admitted['id'],{'child_session':'worker'})
        self.native_results[admitted['id']]={'status':'cancelled','text':''}
        native.retain(self.root,admitted['id'],{})
        stop_at=now()
        unlaunched=native.admit(self.root,'assessment')
        (self.root/'existing.txt').write_text('preserve me\n',newline='\n')
        journal,before=load_run(self.root)
        record={'type':'attachment','sessionId':'s','cwd':str(self.root),'timestamp':stop_at,
                'attachment':{'type':'queued_command','prompt':'Stop','commandMode':'prompt',
                              'origin':{'kind':'human'},'humanTurn':True,
                              'source_uuid':'native-command','delivery_id':'native-delivery'}}
        invalid=[record|{'type':'queue-operation','operation':'enqueue'},
                 record|{'cwd':str(home/'other'),'attachment':record['attachment']|{'source_uuid':'foreign'}},
                 record|{'attachment':record['attachment']|{'origin':{'kind':'task-notification'},'commandMode':'task-notification'}}]
        for event in invalid:
            with path.open('a',newline='\n') as stream:stream.write(json.dumps(event)+'\n')
            cancellation.poll(self.root,attempt=unlaunched['id'])
            self.assertIsNone(cancellation.interrupted(self.root,attempt=unlaunched['id']))
        with path.open('a',newline='\n') as stream:stream.write(json.dumps(record)+'\n')
        locator={'host':'claude','session':'s','transcript_path':str(path)}
        with patch('pathlib.Path.home',return_value=home),patch.object(authority,'native_human',self.native_human_original), \
                patch.object(authority,'native_child',side_effect=authority.Saving('No launch exists')):
            native.decision(self.root,'stop',locator)
            stopped=load_run(self.root)[1];records=journal.records()
            native.decision(self.root,'stop',locator)
            self.assertEqual(journal.records(),records)
        self.assertEqual(stopped['status'],'stopped')
        for key in ('scope_id','granted','review_grants','done','publication'):
            self.assertEqual(stopped.get(key),before.get(key),key)
        self.assertEqual(stopped['attempts'][:-1],before['attempts'][:-1])
        last=stopped['attempts'][-1]
        self.assertEqual((last['id'],last['outcome']),(unlaunched['id'],'cancelled'))
        self.assertNotIn('native_child',last)
        self.assertEqual((self.root/'existing.txt').read_text(),'preserve me\n')
        with self.assertRaises(Refused):native.admit(self.root,'implementation')

    def test_presentation_prose_does_not_block_native_questions_on_either_host(self):
        from .decisions import prepare
        # A first-ever quick fix has no execution control file or run.
        offer=native.prepare_scope(self.root,{'tasks':self.tasks[:1]})['approval']
        for host,name,text_key in (('claude','AskUserQuestion','question'),('codex','request_user_input_async','title')):
            options=([{'label':s,'description':s} for s in offer['options']] if host=='claude' else offer['options'])
            args={'questions':[{text_key:offer['question'],'options':options}]}
            path=Path(self.temp.name)/(host+'.jsonl')
            payload={'session_id':'s','transcript_path':str(path),'hook_event_name':'PreToolUse','tool_name':name,'tool_input':args}
            def record(text,tool=False):
                if host=='claude':
                    return {'sessionId':'s','timestamp':now(),'type':'user' if tool else 'assistant',
                            'message':{'content':[{'type':'tool_result','content':text} if tool else {'type':'text','text':text}]}}
                return {'type':'response_item','timestamp':now(),'payload':{'type':'function_call_output','output':text}
                        if tool else {'type':'message','role':'assistant','content':[{'type':'output_text','text':text}]}}
            with patch('oh.authority._path',return_value=path):
                path.write_text(json.dumps(record('other offer',True))+'\n',newline='\n')
                self.assertEqual(cancellation.hook(self.root,host,payload),{})
                with path.open('a',newline='\n') as stream:stream.write(json.dumps(record(json.dumps(offer),True))+'\n')
                self.assertEqual(cancellation.hook(self.root,host,payload),{})
                with path.open('a',newline='\n') as stream:stream.write(json.dumps(record(offer['disclosure']))+'\n')
                self.assertEqual(cancellation.hook(self.root,host,payload),{})
                args['questions'][0][text_key]='Different question'
                self.assertEqual(cancellation.hook(self.root,host,payload),{})

    def setUp(self):
        super().setUp()
        def cleanup():
            value = cancellation._read(self.root)
            for tool in (value or {}).get('tools', {}).values():
                if tool.get('receipt'):
                    shutil.rmtree(tool['receipt'], ignore_errors=True)
        self.addCleanup(cleanup)

    def launch(self, role='assessment', turn='running-turn'):
        admitted = native.admit(self.root, role)
        native.bind(self.root, admitted['id'], {'child_session': 'worker-' + admitted['id']})
        self.attempt = admitted['id']
        self.worker = 'worker-' + self.attempt
        self.tool('admission', {'attempt_directory': str(Path(admitted['request']).parent)}, use='admission')
        cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'PostToolUse', 'session_id': 's', 'agent_id': self.worker,
            'tool_use_id': 'admission', 'tool_name': 'admission'})
        cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'PreToolUse', 'session_id': 's',
            'turn_id': turn, 'tool_name': 'collaborationwait_agent',
            'tool_input': {}, 'tool_use_id': 'wait'})
        return admitted

    def stop(self, turn='running-turn', session='s', path=None):
        identity = (session, turn)
        if identity not in getattr(self, 'stops', set()):
            self.stops = getattr(self, 'stops', set()) | {identity}
            with (path or self.parent_path).open('a', newline='\n') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'timestamp': now(), 'payload': {
                    'type': 'turn_aborted', 'turn_id': turn, 'reason': 'interrupted'}}) + '\n')
        return cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'Interrupt', 'session_id': session, 'turn_id': turn})

    def tool(self, name, args=None, use='tool', worker=None):
        return cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'PreToolUse', 'session_id': 's',
            'turn_id': 'worker-turn', 'agent_id': worker or self.worker,
            'tool_name': name, 'tool_input': args or {}, 'tool_use_id': use})

    def test_resume_callbacks_require_native_results_and_saved_unreserved_calls_block_successors(self):
        prepared=native.prepare_scope(self.root,{'tasks':self.tasks[:1]})
        native.approve_scope(self.root,prepared['scope_id'],self.human(host='claude'))
        admitted=native.admit(self.root,'assessment')
        native.bind(self.root,admitted['id'],{'child_session':'worker'})
        cancellation.bind(self.root,load_run(self.root)[1]['attempts'][-1],'worker',aliases=['worker-name'])
        operations={admitted['id']:{}}
        with patch.object(authority,'claude_operations',side_effect=lambda state,attempt:operations.get(attempt['id'],{})):
            for number,(name,args) in enumerate((('SendMessage',{'to':'worker-name'}),('SendMessage',{'to':'worker'}),
                                                ('Agent',{'resume':'worker'}),('Task',{'resume':'worker'}))):
                use='resume-'+str(number)
                payload={'session_id':'s','tool_use_id':use,'tool_name':name,'tool_input':args,'hook_event_name':'PreToolUse'}
                self.assertEqual(cancellation.hook(self.root,'claude',payload),{})
                self.assertFalse(cancellation.quiescent(self.root,admitted['id']))
                cancellation.hook(self.root,'claude',payload|{'hook_event_name':'PostToolUse'})
                self.assertFalse(cancellation.quiescent(self.root,admitted['id']))
                operations[admitted['id']][use]={'state':'pending','started':now()}
                cancellation.reconcile_execution(self.root,load_run(self.root)[1]['attempts'][-1])
                self.assertFalse(cancellation.quiescent(self.root,admitted['id']))
                operations[admitted['id']][use]['state']='rejected'
                cancellation.reconcile_execution(self.root,load_run(self.root)[1]['attempts'][-1])
                self.assertTrue(cancellation.quiescent(self.root,admitted['id']))
            self.native_results[admitted['id']]={'status':'completed','text':json.dumps({'difficulty':'standard'})}
            native.retain(self.root,admitted['id'],{})
            self.implement();review=self.reviewed()
            operations[review['id']]={'missing-pre-hook':{'state':'pending','started':now()}}
            with self.assertRaisesRegex(Refused,'unsettled'):native.complete(self.root,review['id'])
            operations[review['id']]['missing-pre-hook']['state']='rejected'
            native.complete(self.root,review['id'])
            denied=cancellation.hook(self.root,'claude',payload|{'tool_use_id':'after-finish'})
            self.assertEqual(denied['hookSpecificOutput']['permissionDecision'],'deny')

    @unittest.skipIf(os.name=='nt','POSIX wrapper deadline; Windows wrapper coverage is separate')
    def test_packaged_callback_denies_known_work_under_contention_before_wrapper_deadline(self):
        from .installation import build
        from .storage import atomic_json,digest,Journal
        self.approve()
        journal,_=load_run(self.root)
        # Construct a valid long immutable history in linear fixture time.
        # Production append intentionally validates its prefix on writes.
        previous=journal.records()[-1]
        for number in range(2000):
            row={'sequence':previous['sequence']+1,'previous':previous['hash'],'id':str(number),'at':now(),
                 'kind':'evidence.attached','data':{'files':{},'summary':'Retained observation '+str(number)+'x'*2048}}
            row['hash']=digest(row);atomic_json(journal.path/f'{row["sequence"]:06}.json',row,immutable=True);previous=row
        self.launch()
        plugin=Path(self.temp.name)/'plugin'/'o-harness'
        build(plugin,'codex')
        installed=subprocess.run([sys.executable,'-I',str(plugin/'core/oh'),'setup','--development'],capture_output=True,text=True)
        self.assertEqual(installed.returncode,0,installed.stderr)
        journal,_=load_run(self.root)
        journal.append('evidence.attached',{'files':{},'summary':'x'*(2*1024*1024)})
        payload={'hook_event_name':'PreToolUse','cwd':str(self.root),'session_id':'s','agent_id':self.worker,
                 'tool_name':'Read','tool_input':{},'tool_use_id':'contended'}
        # Ordinary overlapping callbacks must survive a brief state-file write;
        # immediate denial can cancel a sibling native code-mode call.
        ready=threading.Event()
        def brief_write():
            with cancellation._edit(self.root):
                ready.set();time.sleep(.075)
        writer=threading.Thread(target=brief_write);writer.start();ready.wait(2)
        try:
            with patch.object(Journal,'records',side_effect=AssertionError('Hook reread the complete journal')):
                self.assertEqual(cancellation.hook(self.root,'codex',payload|{'tool_use_id':'brief'}),{})
        finally:writer.join()
        cancellation.hook(self.root,'codex',payload|{'hook_event_name':'PostToolUse','tool_use_id':'brief'})
        command=[sys.executable,'-I',str(plugin/'scripts/native-control.py'),'codex']
        # Exercise the real packaged launcher with the long prefix and a
        # concurrently held control lock, including its subprocess startup.
        ready.clear()
        writer=threading.Thread(target=brief_write);writer.start();ready.wait(2)
        start=time.monotonic()
        result=subprocess.run(command,input=json.dumps(payload),capture_output=True,text=True,timeout=4)
        writer.join()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout or '{}'),{})
        self.assertLess(time.monotonic()-start,2.5)
        cancellation.hook(self.root,'codex',payload|{'hook_event_name':'PostToolUse'})
        with cancellation._edit(self.root):
            start=time.monotonic()
            result=subprocess.run(command,input=json.dumps(payload),capture_output=True,text=True,timeout=4)
            elapsed=time.monotonic()-start
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertLess(elapsed,2.5)
        self.assertEqual(json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'],'deny')
        # An actual old producer could finish its journal before saving control.
        # The checked handoff repairs that gap, not every worker callback.
        self.native_results[self.attempt]={'status':'completed','text':json.dumps({'difficulty':'standard'})}
        with patch.object(cancellation,'close_settled'):
            native.retain(self.root,self.attempt,{})
        self.assertFalse(cancellation._read(self.root)['attempts'][self.attempt]['finished'])
        cancellation.register_owner(self.root,load_run(self.root)[1])
        start=time.monotonic()
        result=subprocess.run(command,input=json.dumps(payload),capture_output=True,text=True,timeout=4)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertLess(time.monotonic()-start,2.5)
        self.assertEqual(json.loads(result.stdout)['hookSpecificOutput']['permissionDecision'],'deny')

    def test_completion_closes_tools_before_journal_and_retries_after_receipt_expiry(self):
        from .storage import Journal
        self.approve();self.launch()
        argv=[sys.executable,'-c','raise AssertionError("closed claim ran")']
        self.tool('Bash',{'command':cancellation.command_line(self.root,self.attempt,argv)},use='queued-command')
        receipt=Path(cancellation._read(self.root)['tools']['queued-command']['receipt'])
        self.native_results[self.attempt]={'status':'completed','text':json.dumps({'difficulty':'standard'})}
        save=cancellation.atomic_json
        def failed_control(path,value,**kwargs):
            if Path(path)==cancellation._path(self.root) and value['attempts'][self.attempt]['finished']:
                raise OSError('control write failed')
            return save(path,value,**kwargs)
        with patch.object(cancellation,'atomic_json',side_effect=failed_control),self.assertRaisesRegex(OSError,'control write failed'):
            native.retain(self.root,self.attempt,{})
        self.assertFalse(load_run(self.root)[1]['attempts'][-1]['finished'])
        self.assertFalse(cancellation._read(self.root)['attempts'][self.attempt]['finished'])
        append=Journal.append;claimed=[];workers=[]
        def queued_claim():
            try:cancellation.owned_command(self.root,self.attempt,argv)
            except Refused:claimed.append('denied')
        def failed_journal(journal,kind,data):
            if kind=='transition' and data['events'][0]['kind']=='attempt.finished':
                self.assertTrue(cancellation._read(self.root)['attempts'][self.attempt]['finished'])
                worker=threading.Thread(target=queued_claim);workers.append(worker);worker.start()
                raise OSError('journal write failed')
            return append(journal,kind,data)
        with patch.object(Journal,'append',failed_journal),self.assertRaisesRegex(OSError,'journal write failed'):
            native.retain(self.root,self.attempt,{})
        for worker in workers:worker.join(2);self.assertFalse(worker.is_alive())
        self.assertEqual(claimed,['denied']);self.assertFalse((receipt/'claimed.json').exists())
        self.assertFalse(load_run(self.root)[1]['attempts'][-1]['finished'])
        self.assertEqual(self.tool('Read',use='after-close')['hookSpecificOutput']['permissionDecision'],'deny')
        with self.assertRaises(Refused):native.admit(self.root,'implementation')
        shutil.rmtree(receipt)  # windows-ok: owned-command receipt files, no Git objects
        self.native_results[self.attempt]['duration_ms']=7  # same report, refreshed native metadata
        completed=native.retain(self.root,self.attempt,{})
        self.assertEqual(completed['outcome'],'assessed')
        journal,state=load_run(self.root);before=journal.records()
        self.assertEqual(state['assessments']['1']['difficulty'],'standard')
        native.retain(self.root,self.attempt,{})
        self.assertEqual(journal.records(),before)

    @unittest.skipUnless(os.name == 'nt', 'Windows hook shell contract')
    def test_packaged_windows_hooks_reserve_commands_and_revoke_workers(self):
        from .installation import build
        plugin = Path(self.temp.name) / 'plugin with spaces & %OH_HOOK_PATH_TEST% !' / 'o-harness'
        environment = patch.dict(os.environ, {'OH_HOOK_PATH_TEST': 'must-not-expand'})
        environment.start(); self.addCleanup(environment.stop)
        build(plugin, 'codex')
        installed = subprocess.run([sys.executable, '-I', str(plugin / 'core/oh'),
                                    'setup', '--development'], capture_output=True, text=True)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        # The packaged hook uses python.cmd, which may select python3.exe while
        # the unittest runner uses python.exe. Reserve the hook's real prefix.
        probe = plugin / 'scripts/probe-python.cmd'
        probe.write_bytes(b'@echo off\r\n@call ".\\python.cmd"\r\n@echo %OH_PY%\r\n')
        selected = subprocess.run(['cmd', '/d', '/c', '.\\probe-python.cmd'],
                                  cwd=probe.parent, capture_output=True, text=True)
        self.assertEqual(selected.returncode, 0, selected.stderr)
        hook_python = selected.stdout.strip().splitlines()[-1]
        self.assertTrue(Path(hook_python).is_file(), selected.stdout)
        hooks = json.loads((plugin / 'hooks/hooks.json').read_text())['hooks']
        self.approve();self.launch()
        data = Path(os.environ['OH_DATA_HOME'])
        revision = json.loads((data / 'runtime/active.json').read_text())['revision']
        home = patch('oh.config.HOME', (data / 'versions' / revision).resolve());home.start();self.addCleanup(home.stop)
        shells = [[str(Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'),
                   '-NoProfile', '-Command']]
        if shutil.which('pwsh'):
            shells.append([shutil.which('pwsh'), '-NoProfile', '-Command'])
        shells.append(None)  # Codex's default cmd runner uses a raw outer quote pair.
        def invoke(shell, event, payload, group=-1):
            hook = hooks[event][group]['hooks'][0]
            command = hook['commandWindows']
            args = [*shell, command] if shell else f'"{os.environ["COMSPEC"]}" /d /s /c "{command}"'
            called = subprocess.run(args, input=json.dumps(payload | {'hook_event_name': event,
                'cwd': str(self.root)}), env=os.environ | {'PLUGIN_ROOT': str(plugin)},
                capture_output=True, text=True, encoding='utf-8', timeout=hook['timeout'])
            self.assertEqual(called.returncode, 0, called.stderr)
            self.assertEqual(called.stderr, '')
            return json.loads(called.stdout) if called.stdout.strip() else {}
        for index, shell in enumerate(shells):
            with self.subTest(shell=shell):
                argv = [sys.executable, '-c', f'print("reserved-{index}")']
                with patch('oh.cancellation.sys.executable', hook_python):
                    command = cancellation.command_line(self.root, self.attempt, argv, windows=True)
                payload = {'session_id': 's', 'agent_id': self.worker, 'turn_id': 'worker-turn',
                           'tool_use_id': f'windows-command-{index}', 'tool_name': 'Bash',
                           'tool_input': {'command': command}}
                result = invoke(shell, 'PreToolUse', payload)
                self.assertEqual(result, {}, result)
                # Execute the exact suggested worker command too, not just its
                # decoded Python argv; PowerShell 5 used to strip the JSON quotes.
                worker_shell = shell or shells[0]
                executed = subprocess.run([*worker_shell, payload['tool_input']['command']],
                                          capture_output=True, text=True)
                self.assertEqual(executed.returncode, 0, executed.stderr)
                self.assertEqual(executed.stdout.strip(), f'reserved-{index}')
                invoke(shell, 'PostToolUse', payload)
        # Exercise the other generated entry points without creating human authority.
        invoke(shells[0], 'UserPromptSubmit', {})
        invoke(shells[0], 'PreToolUse', {}, group=0)
        invoke(shells[0], 'SubagentStart', {'session_id': 's', 'agent_id': self.worker})
        for shell in shells:
            invoke(shell, 'Interrupt', {'session_id': 's', 'turn_id': 'running-turn'})
        denied = invoke(shells[0], 'PreToolUse', payload)
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertIsNotNone(cancellation.interrupted(self.root, attempt=self.attempt))

    def test_stop_and_resume_keep_old_worker_revoked_in_same_and_other_conversations(self):
        # Exercise the packaged control hook on Windows as well as POSIX.
        # Drive the native tool boundary and the real human-answer parser, rather
        # than jumping directly from a stopped attempt into native.resume().
        host_home = Path(self.temp.name) / 'host'
        sessions = host_home / 'sessions'
        sessions.mkdir(parents=True)
        self.parent_path = sessions / 's.jsonl'
        self.parent_path.write_text(json.dumps({'type': 'session_meta', 'payload': {
            'id': 's', 'source': 'vscode', 'cwd': str(self.root)}}) + '\n', newline='\n')
        from .installation import build
        plugin = Path(self.temp.name) / 'plugin' / 'o-harness'
        build(plugin, 'codex')
        installed = subprocess.run([sys.executable, '-I', str(plugin / 'core' / 'oh'),
                                    'setup', '--development'], capture_output=True, text=True)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        def parent_tool(session, turn, name, args=None):
            payload = {'hook_event_name': 'PreToolUse', 'cwd': str(self.root),
                       'session_id': session, 'turn_id': turn, 'tool_name': name,
                       'tool_input': args or {}, 'tool_use_id': identifier()}
            called = subprocess.run([sys.executable, '-I', str(plugin / 'scripts' / 'native-control.py'), 'codex'],
                                    input=json.dumps(payload), capture_output=True, text=True, timeout=5)
            self.assertEqual(called.returncode, 0, called.stderr)
            self.assertEqual(called.stderr, '')
            result = json.loads(called.stdout)
            self.assertEqual(result, {}, (session, turn, name, result))
        def recover(session):
            from .decisions import prepare
            path = sessions / (session + '.jsonl')
            turn, use = identifier(), identifier()
            def append(record):
                with path.open('a', newline='\n') as stream:
                    stream.write(json.dumps(record) + '\n')
            if not path.exists():
                append({'type': 'session_meta', 'payload': {
                    'id': session, 'source': 'vscode', 'cwd': str(self.root)}})
            append({'type': 'event_msg', 'timestamp': now(), 'payload': {
                'type': 'user_message', 'turn_id': turn, 'message': '/oh-deliver same-work'}})
            for name in ('mcp__o_harness__status', 'collaborationlist_agents',
                         'mcp__o_harness__resource', 'mcp__o_harness__resume',
                         'mcp__o_harness__decision_request'):
                parent_tool(session, turn, name)
            prepared = prepare(self.root, 'resume')
            append(self.offer_record('codex',session,prepared,now()))
            args = {'questions': [{'title': prepared['question'], 'options': prepared['options']}]}
            parent_tool(session, turn, 'request_user_input_async', args)
            # Preparing and displaying a question cannot launch replacement work.
            before_answer = len(load_run(self.root)[1]['attempts'])
            with self.assertRaises(Refused):
                native.admit(self.root, 'assessment')
            append({'type': 'response_item', 'timestamp': now(), 'payload': {
                'type': 'function_call', 'name': 'request_user_input_async',
                'call_id': use, 'arguments': json.dumps(args)}})
            answer = '<send_user_message_question_reply>\n' + json.dumps([{
                'questionItemId': json.dumps(['request_user_input_async', use, 0]),
                'question': prepared['question'], 'answer': 'Resume saved work'
            }]) + '\n</send_user_message_question_reply>\n'
            append({'type': 'event_msg', 'timestamp': now(), 'payload': {
                'type': 'item_completed', 'thread_id': session, 'turn_id': turn,
                'item': {'type': 'UserMessage', 'id': identifier(),
                         'content': [{'type': 'text', 'text': answer}]}}})
            locator = {'host': 'codex', 'session': session, 'decision': prepared['decision']}
            parent_tool(session, turn, 'mcp__o_harness__resume', {'human': locator})
            with patch.dict(os.environ, {'CODEX_HOME': str(host_home), 'CODEX_THREAD_ID': session}), \
                    patch('oh.authority.native_human', side_effect=self.native_human_original), \
                    patch('oh.authority.coordinator', side_effect=native_coordinator):
                native.resume(self.root, locator)
                # Replaying the same accepted answer has no extra charge or transfer.
                records = load_run(self.root)[0].records()
                native.resume(self.root, locator)
                self.assertEqual(load_run(self.root)[0].records(), records)
            self.assertEqual(len(load_run(self.root)[1]['attempts']), before_answer)
            for name in ('mcp__o_harness__status', 'mcp__o_harness__resource',
                         'mcp__o_harness__attempt_admit'):
                parent_tool(session, turn, name)
            return turn
        self.approve()
        self.launch()
        old = self.attempt
        partial = self.root / 'partial.txt'
        partial.write_text('keep this')
        self.stop()
        self.native_results[old] = {'text': 'Old worker claims success', 'status': 'completed'}
        selected=native.select(self.root)
        self.assertEqual(selected['status'], 'running')
        self.assertIsNotNone(selected['execution']['interruption'])
        self.assertEqual(native.saved_work(self.root)['saved_work'][0]['execution'],selected['execution'])
        self.assertEqual(self.tool('apply_patch')['hookSpecificOutput']['permissionDecision'], 'deny')
        before = load_run(self.root)[1]['granted']
        fresh_turn = recover('s')
        state = load_run(self.root)[1]
        self.assertEqual(state['human']['session'], 's')
        self.assertEqual(state['attempts'][0]['outcome'], 'cancelled')
        self.assertEqual(state['granted'], before)
        self.assertEqual(partial.read_text(), 'keep this')
        fresh = native.admit(self.root, 'assessment')
        native.bind(self.root, fresh['id'], {'child_session': 'fresh-worker'})
        cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'PreToolUse', 'session_id': 's', 'turn_id': fresh_turn,
            'tool_name': 'collaborationwait_agent', 'tool_input': {}, 'tool_use_id': 'fresh-wait'})
        self.stop()  # Duplicate old interruption must not revoke the fresh attempt.
        self.assertIsNone(cancellation.interrupted(self.root, attempt=fresh['id']))
        self.assertEqual(self.tool('apply_patch')['hookSpecificOutput']['permissionDecision'], 'deny')
        self.stop(fresh_turn)
        self.native_results[fresh['id']] = {'text': '', 'status': 'cancelled'}
        other_turn = recover('new-parent')
        state = load_run(self.root)[1]
        self.assertEqual(state['human']['session'], 'new-parent')
        self.assertEqual(state['granted'], before)
        self.assertEqual([a['outcome'] for a in state['attempts']], ['cancelled', 'cancelled'])
        denied = cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'PreToolUse', 'session_id': 's', 'turn_id': 'running-turn',
            'tool_name': 'apply_patch', 'tool_input': {}, 'tool_use_id': 'old-parent-edit'})
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'], 'deny')
        # Continue the recovered run through its real checks, review receipt and
        # completion. Native model results are fixtures; workflow gates are not.
        parent_tool('new-parent', other_turn, 'mcp__o_harness__attempt_admit')
        self.assess()
        self.implement()
        parent_tool('new-parent', other_turn, 'mcp__o_harness__verify')
        reviewed = self.reviewed('Review complete.\nOH-REVIEW-DECISION: {"verdict":"clean","findings":[]}\n'
                                 'Checked the exact recovered candidate and its retained partial work.')
        parent_tool('new-parent', other_turn, 'mcp__o_harness__complete')
        native.complete(self.root, reviewed['id'])
        final = load_run(self.root)[1]
        self.assertEqual(len(final['done']), 1)
        self.assertEqual(sum(a['role'] == 'review' for a in final['attempts']), 1)
        self.assertEqual(partial.read_text(), 'keep this')
        self.assertFalse(final.get('published'))

    def test_command_stop_kills_owned_descendants_and_returns_cancellation(self):
        self.approve()
        self.launch()
        heartbeat = self.root / 'heartbeat'
        descendant = 'import sys,time\nwhile True:\n open(sys.argv[1],"a").write(".");time.sleep(.03)'
        leader = ('import subprocess,sys,time;'
                  'subprocess.Popen([sys.executable,"-c",sys.argv[1],sys.argv[2]]);time.sleep(30)')
        argv = [sys.executable, '-c', leader, descendant, str(heartbeat)]
        line = cancellation.command_line(self.root, self.attempt, argv)
        self.assertEqual(self.tool('Bash', {'command': line}, use='command'), {})
        invocation = cancellation.command_prefix(self.root, self.attempt) + [json.dumps(argv)]
        if sys.platform == 'darwin':
            # The native shell must not need permission to write OH's private state.
            policy = '(version 1)(allow default)(deny file-write* (subpath ' + json.dumps(os.environ['OH_DATA_HOME']) + '))'
            invocation = ['/usr/bin/sandbox-exec', '-p', policy, *invocation]
        child = subprocess.Popen(invocation, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            end = time.monotonic() + 5
            while not heartbeat.exists() and child.poll() is None and time.monotonic() < end:
                time.sleep(.02)
            if child.poll() is not None:
                stdout, stderr = child.communicate()
                self.fail('Owned command exited before starting: ' + stdout + stderr)
            self.assertTrue(heartbeat.exists())
            self.stop()
        finally:
            self.stop()
            stdout, stderr = child.communicate(timeout=10)
        self.assertEqual(child.returncode, 130, stdout + stderr)
        size = heartbeat.stat().st_size
        time.sleep(.15)
        self.assertEqual(heartbeat.stat().st_size, size)
        self.assertTrue(cancellation.quiescent(self.root, self.attempt))
        self.assertEqual(self.tool('Bash', {'command': line})['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertEqual(self.tool('exec_command', {'cmd': line})['hookSpecificOutput']['permissionDecision'], 'deny')
        # A reboot may remove the private temp receipt. An ended shell call or
        # missing directory is insufficient; only a verified later boot settles it.
        receipt = Path(cancellation._read(self.root)['tools']['command']['receipt'])
        shutil.rmtree(receipt)  # windows-ok: private temp JSON receipts, no Git objects or read-only files
        self.assertFalse(cancellation.quiescent(self.root, self.attempt))
        self.native_results[self.attempt] = {'status': 'cancelled', 'text': ''}
        answer = self.resume_choice()
        with patch('oh.system.boot_time', return_value=0):
            with self.assertRaisesRegex(Refused, 'cleanup is still pending'):
                native.resume(self.root, answer)
        with patch('oh.system.boot_time', return_value=time.time()+1):
            native.resume(self.root, answer)
        self.assertTrue(cancellation.quiescent(self.root, self.attempt))
        self.assertFalse(receipt.exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows native wrapper termination and job cleanup')
    def test_killed_owned_wrapper_receipt_recovers_with_the_same_resume_answer(self):
        self.approve(); self.launch()
        heartbeat = self.root / 'owned-started'
        argv = [sys.executable, '-c',
                'import pathlib,sys,time;pathlib.Path(sys.argv[1]).write_text("started");time.sleep(30)',
                str(heartbeat)]
        line = cancellation.command_line(self.root, self.attempt, argv)
        self.assertEqual(self.tool('Bash', {'command': line}, use='command'), {})
        invocation = cancellation.command_prefix(self.root, self.attempt) + [json.dumps(argv)]
        wrapper = subprocess.Popen(invocation, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        receipt = Path(cancellation._read(self.root)['tools']['command']['receipt'])
        try:
            until = time.monotonic() + 10
            while not heartbeat.exists() and wrapper.poll() is None and time.monotonic() < until:
                time.sleep(.02)
            self.assertTrue(heartbeat.exists())
            self.assertTrue((receipt / 'process.json').exists())
            wrapper.kill()  # Native TaskStop can kill the wrapper before its finally block.
            wrapper.communicate(timeout=10)
            self.assertFalse((receipt / 'result.json').exists())
            self.assertFalse(cancellation.quiescent(self.root, self.attempt))
            self.stop()
            self.native_results[self.attempt] = {'status': 'cancelled', 'text': ''}
            answer = self.resume_choice()
            before = load_run(self.root)[1]
            process = (receipt / 'process.json').read_text()
            claimed = read_json(receipt / 'claimed.json')
            # Neither shell termination nor unrelated/missing process evidence is cleanup.
            with patch('oh.system.boot_time', return_value=0):
                for missing in ('process', 'claim'):
                    with self.subTest(missing=missing):
                        if missing == 'process':
                            (receipt / 'process.json').unlink()
                        else:
                            (receipt / 'claimed.json').write_text(json.dumps(claimed | {'attempt': 'foreign'}))
                        with self.assertRaisesRegex(Refused, 'cleanup is still pending'):
                            native.resume(self.root, answer)
                        self.assertFalse(cancellation.quiescent(self.root, self.attempt))
                        (receipt / 'process.json').write_text(process)
                        (receipt / 'claimed.json').write_text(json.dumps(claimed))
                native.resume(self.root, answer)
            state = load_run(self.root)[1]
            self.assertEqual(state['attempts'][-1]['outcome'], 'cancelled')
            self.assertEqual(state['granted'], before['granted'])
            self.assertEqual(native.select(self.root)['reviews_used'], 0)
            self.assertTrue(cancellation.quiescent(self.root, self.attempt))
            self.assertFalse((receipt / 'result.json').exists())  # Cleanup never invents a successful command.
            records = load_run(self.root)[0].records()
            native.resume(self.root, answer)
            self.assertEqual(load_run(self.root)[0].records(), records)
        finally:
            if wrapper.poll() is None:
                wrapper.kill(); wrapper.communicate(timeout=10)

    def test_bound_codex_worker_tracks_command_when_callback_is_missing(self):
        self.approve()
        self.launch()
        argv = [sys.executable, '-c', 'pass']
        with patch.dict(os.environ, CODEX_THREAD_ID='other-worker'), self.assertRaises(Refused):
            cancellation.owned_command(self.root, self.attempt, argv)
        with patch.dict(os.environ, CODEX_THREAD_ID=self.worker):
            # The first command finished, but its PostToolUse and the next
            # command's PreToolUse were both lost.
            first = [sys.executable, '-c', 'pass', 'first']
            self.tool('exec_command', {'cmd': cancellation.command_line(self.root, self.attempt, first)})
            self.assertEqual(cancellation.owned_command(self.root, self.attempt, first), 0)
            self.assertEqual(cancellation.owned_command(self.root, self.attempt, argv), 0)
            command, = cancellation._read(self.root)['commands'].values()
            self.assertEqual(command['attempt'], self.attempt)
            self.assertEqual(command['returncode'], 0)
            self.assertTrue(command['process']['pid'])
            self.assertTrue(cancellation.quiescent(self.root, self.attempt))
            self.stop()
            with self.assertRaisesRegex(Refused, 'Stop'):
                cancellation.owned_command(self.root, self.attempt, argv)
            self.assertEqual(len(cancellation._read(self.root)['commands']), 1)

    def test_native_permissions_are_not_granted_and_literal_command_boundaries_are_checked(self):
        self.approve()
        self.launch()
        argv = [sys.executable, '-c', "print('a; b')"]
        for name, key in (('Bash', 'command'), ('PowerShell', 'command'),
                          ('exec_command', 'cmd'), ('functions.exec_command', 'cmd')):
            for windows in ((False, True) if os.name == 'nt' else (False,)):
                with self.subTest(name=name, windows=windows):
                    line = cancellation.command_line(self.root, self.attempt, argv, windows=windows)
                    use = name + str(windows)
                    self.assertEqual(self.tool(name, {key: line}, use=use), {})
                    self.assertEqual(cancellation._read(self.root)['tools'][use]['kind'], 'command')
                    for suffix in ('; echo unowned', ' && echo unowned', '\\necho unowned'):
                        self.assertEqual(self.tool(name, {key: line + suffix})['hookSpecificOutput']['permissionDecision'], 'deny')
            self.assertEqual(self.tool(name, {key: 'echo unowned'})['hookSpecificOutput']['permissionDecision'], 'deny')
            self.assertEqual(self.tool(name, {})['hookSpecificOutput']['permissionDecision'], 'deny')
        # A native exec_command reservation must be consumable by the actual wrapper.
        from .worker_checks import command_format
        literals=['C:\\a path\\quoted "value"',"single'quote",'', 'line\nnext','a; $(not executed)']
        native_argv = [sys.executable, '-X', 'utf8', '-c', 'import sys,json; print(json.dumps(sys.argv[1:]))',*literals]
        before=cancellation._read(self.root)
        from .config import HOME
        rendered=subprocess.run([sys.executable,'-I',str(HOME/'oh'),'--root',str(self.root),
                                 'command-format','--argv',json.dumps(native_argv),'--',self.attempt],
                                capture_output=True,text=True)
        self.assertEqual(rendered.returncode,0,rendered.stderr)
        formatted=json.loads(rendered.stdout)
        self.assertEqual(cancellation._read(self.root),before)  # formatting reserves and executes nothing
        native_line=formatted['powershell' if os.name=='nt' else 'bash']
        invocation = ['powershell.exe','-NoProfile','-Command',native_line] if os.name=='nt' else ['bash','-c',native_line]
        # A different pending command cannot be treated as a missed callback.
        with patch.dict(os.environ, CODEX_THREAD_ID=self.worker), self.assertRaises(Refused):
            cancellation.owned_command(self.root, self.attempt, native_argv)
        self.assertEqual(self.tool('exec_command', {'cmd': native_line}, use='native-command'), {})
        executed = subprocess.run(invocation, capture_output=True, text=True)
        self.assertEqual(executed.returncode, 0, executed.stderr)
        self.assertEqual(json.loads(executed.stdout),literals)
        with self.assertRaisesRegex(Refused, 'no native hook reservation'):
            cancellation.owned_command(self.root, self.attempt, native_argv)
        # A read-only reviewer needs a direct helper call: no outer pipe and no
        # scratch-file edit merely to validate its final report.
        report = 'Review complete.\nOH-REVIEW-DECISION: {"verdict":"clean","findings":[]}\nChecked the candidate.'
        command = cancellation.command_prefix(self.root, self.attempt)[:-3] + ['review-check', '--text', report]
        self.assertEqual(self.tool('Bash', {'command': shlex.join(command)}, use='review-format'), {})
        checked = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertTrue(json.loads(checked.stdout)['valid'])
        # A recovery instruction must execute in Claude's Bash on Windows too.
        # OS-based PowerShell guidance previously made the retry fail in Bash.
        from .system import executable
        guidance = cancellation._shell_guidance(command, 'claude', 'Bash')
        checked = subprocess.run([executable('bash'), '-c', guidance.removeprefix('Bash: ')],
                                 capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertTrue(json.loads(checked.stdout)['valid'])
        if os.name == 'nt':
            # Native Bash agents also spell Windows helper paths with forward slashes.
            forward=[word.replace('\\','/') if os.path.isabs(word) else word for word in command]
            self.assertEqual(self.tool('Bash', {'command':shlex.join(forward)},use='forward-helper'),{})
            record=cancellation._read(self.root)['attempts'][self.attempt]
            admission=cancellation.command_prefix(self.root,self.attempt)[:-3]+['admission',record['directory']]
            admission=[word.replace('\\','/') if os.path.isabs(word) else word for word in admission]
            self.assertEqual(self.tool('Bash',{'command':shlex.join(admission)},use='forward-admission'),{})
            foreign=admission.copy();foreign[0]+='.other'
            self.assertEqual(self.tool('Bash',{'command':shlex.join(foreign)})['hookSpecificOutput']['permissionDecision'],'deny')
            owned=cancellation.command_prefix(self.root,self.attempt)
            owned=[word.replace('\\','/') if os.path.isabs(word) else word for word in owned]
            self.assertEqual(cancellation._owned_argv(self.root,self.attempt,shlex.join(owned+[json.dumps(argv)])),argv)
            guidance = cancellation._shell_guidance(command, 'codex', 'Bash')
            _, powershell = guidance.split('\nPowerShell: ', 1)
            checked = subprocess.run(['powershell.exe', '-NoProfile', '-Command', powershell],
                                     capture_output=True, text=True)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertTrue(json.loads(checked.stdout)['valid'])
            invalid = cancellation.shell_line(command[:-1]+['No decision header.'],windows=True)
            checked = subprocess.run(['powershell.exe', '-NoProfile', '-Command', invalid],
                                     capture_output=True, text=True)
            self.assertNotEqual(checked.returncode,0,checked.stdout)
            missing = cancellation.shell_line([str(self.root/'absent-python.exe'), '--version'],windows=True)
            checked = subprocess.run(['powershell.exe', '-NoProfile', '-Command', missing],
                                     capture_output=True, text=True)
            self.assertNotEqual(checked.returncode,0,checked.stdout)
        self.stop()
        with self.assertRaises(Refused):command_format(self.root,self.attempt,native_argv)

    def test_native_stop_cancels_configured_checks_without_recording_a_pass(self):
        # Exercise configured-check process ownership through the Windows Job Object.
        heartbeat = Path(self.temp.name) / 'checking'
        command = [sys.executable, '-c',
                   'import pathlib,sys,time;print("before native stop",flush=True);pathlib.Path(sys.argv[1]).write_text("running");time.sleep(30)',
                   str(heartbeat)]
        configure(self.root, checks=[{'name': 'long-check', 'command': command}])
        self.approve()
        self.assess()
        self.launch('implementation')
        grant = load_run(self.root)[1]['granted']
        partial = self.root / 'partial.txt'
        partial.write_text('preserved implementation')
        # Desktop's nested MCP failures have their own item ID, distinct from
        # the enclosing functions.exec call. Failed calls have no PostToolUse.
        self.tool('mcp__o_harness__verify', use='failed-check')
        with self.parent_path.open('a', newline='\n') as stream:
            stream.write(json.dumps({'type': 'event_msg', 'payload': {
                'type': 'item_completed', 'thread_id': self.worker, 'turn_id': 'worker-turn',
                'item': {'type': 'McpToolCall', 'id': 'failed-check', 'status': 'failed',
                         'result': {'content': [{'type': 'text', 'text': 'OH exited with 1'}],
                                    'isError': True}}}}) + '\n')
        self.tool('mcp__o_harness__verify', use='interrupted-check')
        # The shell helper on either host must use the same cleanup proof.
        prefix = cancellation.command_prefix(self.root, self.attempt)[:-3]
        unbound = shlex.join(prefix + ['verify'])
        self.assertEqual(self.tool('Bash', {'command': unbound})['hookSpecificOutput']['permissionDecision'], 'deny')
        helper = shlex.join(prefix + ['verify', '--attempt', self.attempt])
        self.assertEqual(self.tool('Bash', {'command': helper}, use='queued-shell-check'), {})
        outcomes = []
        cleaning, release = threading.Event(), threading.Event()
        original_end = cancellation.ended_command
        def end(*args):
            original_end(*args)
            cleaning.set()
            if not release.wait(10):
                raise AssertionError('Verification cleanup did not release')
        def verify():
            try:
                outcomes.append(native.verify(self.root, attempt_id=self.attempt))
            except Refused as exc:
                outcomes.append(str(exc))
        with patch('oh.cancellation.ended_command', side_effect=end):
            thread = threading.Thread(target=verify)
            thread.start()
            try:
                # Wait for the child, including Git and fingerprint preparation.
                # An early helper exit fails immediately with its actual result.
                until = time.monotonic() + 30
                while not heartbeat.exists() and thread.is_alive() and time.monotonic() < until:
                    thread.join(.02)
                self.assertTrue(heartbeat.exists(), f'Configured check did not start: {outcomes!r}')
                self.stop()
                answer = self.resume_choice(session='new-parent')
                self.native_results[self.attempt] = {'status': 'cancelled', 'text': ''}
                self.assertTrue(cleaning.wait(5))
                with self.assertRaisesRegex(Refused, 'still executing'):
                    native.retain(self.root,self.attempt,{})
                # Even with no process left, the helper must finish its locked
                # work before Resume can transfer ownership.
                with self.assertRaisesRegex(Refused, 'still executing'):
                    native.resume(self.root, answer)
                self.assertNotEqual(load_run(self.root)[1]['human']['session'], 'new-parent')
            finally:
                release.set()
                self.stop()
                thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(outcomes), 1)
        self.assertIn('Native Stop ended', outcomes[0])
        logs=list((Path(os.environ['OH_DATA_HOME'])/'verification').glob('*/logs/*/capture.json'))
        self.assertEqual(len(logs),1)
        recorded=read_json(logs[0])
        self.assertEqual(recorded['attempt'],self.attempt)
        self.assertEqual(recorded['cancellation'],['native_stop'])
        self.assertIn('before native stop',Path(recorded['stdout']['path']).read_text())
        # The interrupted MCP call has no completion callback or output record.
        with cancellation._edit(self.root) as value:
            value['commands']['uncertain-cleanup'] = {'attempt': self.attempt, 'started': now()}
        with self.assertRaisesRegex(Refused, 'cleanup is still pending'):
            native.resume(self.root, answer)
        with cancellation._edit(self.root) as value:
            value['commands']['uncertain-cleanup']['ended'] = now()
        native.resume(self.root, answer)
        self.assertTrue(cancellation.quiescent(self.root, self.attempt))
        self.assertFalse(load_run(self.root)[1].get('verification'))
        recovered = load_run(self.root)[1]
        self.assertEqual(recovered['human']['session'], 'new-parent')
        self.assertEqual(recovered['granted'], grant)
        self.assertEqual(recovered['attempts'][-1]['outcome'], 'cancelled')
        self.assertEqual(partial.read_text(), 'preserved implementation')
        tools = cancellation._read(self.root)['tools']
        for key in ('failed-check','interrupted-check','queued-shell-check'):
            self.assertNotIn(key,tools)
        replacement = native.admit(self.root, 'implementation')
        native.bind(self.root, replacement['id'], {'child_session': 'replacement-worker'})
        # A delayed shell helper must refuse even on hosts without a caller
        # environment variable. It cannot select the newly admitted author.
        with patch.dict(os.environ, {'CODEX_THREAD_ID': '', 'OH_NATIVE_SESSION_ID': ''}):
            with self.assertRaisesRegex(Refused, 'ended attempt'):
                native.verify(self.root, attempt_id=self.attempt)
            delayed = subprocess.run(prefix + ['verify', '--attempt', self.attempt],
                                     capture_output=True, text=True, timeout=5)
            self.assertNotEqual(delayed.returncode, 0)
            self.assertIn('ended attempt', delayed.stderr)
        self.assertEqual(self.tool('apply_patch')['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_stop_revokes_worker_without_waiting_for_an_ordinary_tool_callback(self):
        self.approve()
        self.launch()
        self.assertEqual(self.tool('apply_patch', use='edit'), {})
        self.stop()
        answer = self.resume_choice()
        self.native_results[self.attempt] = {'status': 'completed', 'text': ''}
        native.resume(self.root, answer)
        self.assertEqual(self.tool('apply_patch')['hookSpecificOutput']['permissionDecision'],'deny')
        self.assertEqual(load_run(self.root)[1]['human']['turn'], answer['turn'])

    @unittest.skipIf(os.name == 'nt', 'POSIX native shell SIGTERM; Windows host kills use native job cleanup')
    def test_native_shell_termination_cleans_configured_check_before_exit(self):
        import signal
        heartbeat = Path(self.temp.name) / 'signal-check'
        child_code = 'import pathlib,sys,time;print("before shell termination",flush=True);pathlib.Path(sys.argv[1]).write_text("started");time.sleep(30)'
        command = [sys.executable, '-c', child_code, str(heartbeat)]
        configure(self.root, checks=[{'name': 'signal-check', 'command': command}])
        self.approve(); self.assess()
        for number in (signal.SIGTERM, signal.SIGKILL):  # windows-ok: this POSIX signal test is skipped on Windows
            with self.subTest(signal=number):
                heartbeat.unlink(missing_ok=True)
                self.launch('implementation', turn='signal-' + str(number))
                argv = cancellation.command_prefix(self.root, self.attempt)[:-3] + ['verify', '--attempt', self.attempt]
                process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    until = time.monotonic() + 10
                    while not heartbeat.exists() and process.poll() is None and time.monotonic() < until:
                        time.sleep(.02)
                    self.assertTrue(heartbeat.exists())
                    process.send_signal(number)
                    out, err = process.communicate(timeout=10)
                    self.assertEqual(process.returncode, 130 if number == signal.SIGTERM else -number, out + err)
                    records = [c for c in cancellation._read(self.root)['commands'].values() if c['attempt'] == self.attempt]
                    self.assertEqual(len(records), 1)
                    self.assertEqual(bool(records[0].get('ended')), number == signal.SIGTERM)
                    self.assertFalse(load_run(self.root)[1].get('verification'))
                    logs=list((Path(os.environ['OH_DATA_HOME'])/'verification').glob('*/logs/*/capture.json'))
                    matching=[read_json(path) for path in logs if read_json(path).get('attempt')==self.attempt]
                    self.assertEqual(len(matching),1)
                    recorded=matching[0]
                    self.assertIn('before shell termination',Path(recorded['stdout']['path']).read_text())
                    if number==signal.SIGTERM:
                        self.assertEqual(recorded['error']['type'],'KeyboardInterrupt')
                        self.assertIsNotNone(recorded['finished'])
                    else:
                        self.assertIsNone(recorded['finished'])
                        self.assertIsNone(recorded['returncode'])
                    self.stop('signal-' + str(number), session=load_run(self.root)[1]['human']['session'])
                    self.native_results[self.attempt] = {'status': 'cancelled', 'text': ''}
                    native.resume(self.root, self.resume_choice(session='new-parent'))
                    self.assertEqual(load_run(self.root)[1]['attempts'][-1]['outcome'], 'cancelled')
                    self.assertTrue(cancellation.quiescent(self.root, self.attempt))
                finally:
                    if process.poll() is None:
                        process.terminate(); process.communicate(timeout=10)

    def test_saved_native_interruption_recovers_missed_callback_on_both_hosts(self):
        self.approve()
        state = load_run(self.root)[1]
        for host in ('codex', 'claude'):
            with self.subTest(host=host):
                transcript = self.root / (host + '.jsonl')
                transcript.write_text('', newline='\n')
                source = state['human'] | {'host': host, 'session': host, 'turn': host,
                                          'at': now(), 'transcript_path': str(transcript)}
                owned = state | {'human': source, 'host': host}
                attempt = {'id': identifier(), 'evidence': str(self.root / host)}
                cancellation.register_attempt(self.root, owned, attempt)
                cancellation.bind(self.root, attempt, 'child-' + host)
                if host == 'codex':
                    event = {'type': 'event_msg', 'timestamp': now(),
                             'payload': {'type': 'turn_aborted', 'turn_id': host, 'reason': 'interrupted'}}
                else:
                    event = {'type': 'user', 'timestamp': now(), 'sessionId': host, 'uuid': host,
                             'message': {'content': [{'type': 'text', 'text': '[Request interrupted by user]'}]}}
                # A partial save cannot be parsed or allow fresh work.
                text = json.dumps(event)
                transcript.write_text(text[:30], newline='\n')
                self.assertFalse(cancellation.poll(self.root, attempt=attempt['id']))
                self.assertIsNone(cancellation.interrupted(self.root, attempt=attempt['id']))
                with self.assertRaisesRegex(Refused, 'still being saved'):
                    cancellation.guard(self.root, attempt=attempt['id'])
                with transcript.open('a', newline='\n') as stream:
                    stream.write(text[30:] + '\n')
                if host == 'codex':
                    delayed = (datetime.fromisoformat(event['timestamp']) + timedelta(seconds=2)).isoformat()
                    with patch('oh.cancellation.now', return_value=delayed):
                        cancellation.hook(self.root, host, {
                            'hook_event_name': 'Interrupt', 'session_id': host, 'turn_id': host})
                self.assertTrue(cancellation.poll(self.root, attempt=attempt['id']))
                self.assertEqual(cancellation.interrupted(self.root, attempt=attempt['id'])['at'], event['timestamp'])
                with self.assertRaisesRegex(Refused, 'Native Stop ended'):
                    cancellation.guard(self.root, attempt=attempt['id'])
                # A new owner starts after that Stop; old saved records do not stop it again.
                resumed_at = (datetime.fromisoformat(event['timestamp']) + timedelta(seconds=1)).isoformat()
                fresh = owned | {'human': source | {'turn': 'fresh', 'at': resumed_at}}
                with cancellation.continuation(self.root, owned, fresh['human']):
                    pass
                fresh_attempt = {'id': identifier(), 'evidence': str(self.root / ('fresh-' + host))}
                cancellation.register_attempt(self.root, fresh, fresh_attempt)
                self.assertIsNone(cancellation.interrupted(self.root, attempt=fresh_attempt['id']))
                cancellation.guard(self.root, attempt=fresh_attempt['id'])

    def test_stop_during_resume_does_not_restart_work_and_late_report_stays_cancelled(self):
        self.approve()
        for session in ('s', 'another-parent'):
            with self.subTest(session=session):
                running = 'running-' + session
                self.launch(turn=running)
                self.stop(running)
                path = self.parent_path if session == 's' else Path(self.temp.name) / 'another-parent.jsonl'
                if not path.exists(): path.write_text('', newline='\n')
                answer = self.resume_choice(session=session, at=now(), transcript_path=str(path))
                cancellation.hook(self.root, 'codex', {
                    'hook_event_name': 'PreToolUse', 'session_id': session, 'turn_id': answer['turn'],
                    'tool_name': 'resume', 'tool_input': {}, 'tool_use_id': 'resuming'})
                def result(*args):
                    self.stop(answer['turn'], session=session, path=path)
                    raise authority.Saving('The model is still generating')
                with patch('oh.authority.native_result', side_effect=result):
                    with self.assertRaisesRegex(Refused, 'stopped after this Resume answer'):
                        native.resume(self.root, answer)
                state = load_run(self.root)[1]
                self.assertNotEqual(state['human']['turn'], answer['turn'])
                self.assertEqual(state['attempts'][-1]['outcome'], 'cancelled')
                self.native_results[self.attempt] = {
                    'status': 'completed', 'text': json.dumps({'summary': 'Late evidence',
                        'findings': [{'severity': 'blocking', 'description': 'Keep this finding'}]})}
                native.retain(self.root, self.attempt, {})
                retained = load_run(self.root)[1]['attempts'][-1]
                self.assertEqual(retained['outcome'], 'cancelled')
                self.assertEqual(retained['findings'], [])
                self.assertEqual(read_json(retained['late_report']['path'])['findings'][0]['description'], 'Keep this finding')
                native.resume(self.root, self.resume_choice())

    def _ordinary_tool_handoff(self, host):
        prepared=native.prepare_scope(self.root,{'tasks':self.tasks[:1]})
        native.approve_scope(self.root,prepared['scope_id'],self.human(host=host))
        admitted=native.admit(self.root,'assessment')
        native.bind(self.root,admitted['id'],{'child_session':'worker'})
        before=load_run(self.root)[1]
        initial=cancellation._read(self.root)['tools']
        # The failed 0010 image had no inner completion callback. An arbitrary
        # other native tool must behave the same way, without a tool-name list.
        for name in ('view_image','apply_patch','mcp__example__operation'):
            for use in (name,None):
                self.assertEqual(cancellation.hook(self.root,host,{
                    'hook_event_name':'PreToolUse','session_id':'s','agent_id':'worker',
                    'tool_name':name,'tool_input':{},'tool_use_id':use}),{})
        helper=shlex.join(cancellation.command_prefix(self.root,admitted['id'])[:-3]+['status'])
        self.assertEqual(cancellation.hook(self.root,host,{
            'hook_event_name':'PreToolUse','session_id':'s','agent_id':'worker',
            'tool_name':'Bash','tool_input':{'command':helper},'tool_use_id':'helper'}),{})
        self.assertEqual(cancellation._read(self.root)['tools'],initial)
        legacy={name:{'attempt':admitted['id'],'kind':'tool','name':name,'started':now()}
                for name in ('view_image','mcp__example__operation','OH helper')}
        with cancellation._edit(self.root) as value:value['tools'].update(legacy)
        # Removing individual callbacks never substitutes for the worker result.
        with self.assertRaises(authority.Saving):native.retain(self.root,admitted['id'],{})
        self.native_results[admitted['id']]={'status':'completed','text':json.dumps({'difficulty':'standard'})}
        with cancellation._edit(self.root) as value:
            value['commands']['running']={'attempt':admitted['id'],'started':now()}
        with self.assertRaisesRegex(Refused,'Owned execution'):native.retain(self.root,admitted['id'],{})
        with cancellation._edit(self.root) as value:value['commands']['running'].update(ended=now(),returncode=0)
        self.assertEqual(native.retain(self.root,admitted['id'],{})['outcome'],'assessed')
        native.resume(self.root,self.resume_choice(host=host))
        after=load_run(self.root)[1]
        for key in ('granted','scope_id','config'):self.assertEqual(after[key],before[key])
        self.assertEqual(len(after['attempts']),1)
        self.assertEqual(after['done'],[])
        # Adoption does not fabricate completion for historical tool rows, even
        # when a delayed post-hook arrives after the attempt has been retained.
        cancellation.hook(self.root,host,{'hook_event_name':'PostToolUse','session_id':'s',
            'agent_id':'worker','tool_use_id':'view_image'})
        self.assertEqual({k:cancellation._read(self.root)['tools'][k] for k in legacy},legacy)
        denied=cancellation.hook(self.root,host,{'hook_event_name':'PreToolUse','session_id':'s',
            'agent_id':'worker','tool_name':'Read','tool_use_id':'late'})
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'],'deny')

    def test_codex_handoff_uses_worker_and_owned_execution_not_tool_callbacks(self):
        self._ordinary_tool_handoff('codex')

    def test_claude_handoff_uses_worker_and_owned_execution_not_tool_callbacks(self):
        self._ordinary_tool_handoff('claude')

    def test_child_only_stop_rejects_older_resume_but_coordinator_cleanup_does_not(self):
        home = Path(self.temp.name) / 'host'
        parent = home / '.claude/projects/p/parent.jsonl'
        child = parent.with_suffix('') / 'subagents/agent-child.jsonl'
        child.parent.mkdir(parents=True)
        parent.write_text('', newline='\n')
        other = parent.with_name('other.jsonl'); other.write_text('', newline='\n')
        stamp = lambda seconds: '2026-10-20T12:00:' + seconds + 'Z'
        original = {'host': 'claude', 'session': 'parent', 'turn': 'original',
                    'prompt': 'approved', 'at': stamp('00'), 'transcript_path': str(parent)}
        attempt = {'id': 'child-stop-attempt', 'started_at': stamp('01'), 'evidence': str(child.parent),
                   'parent': original, 'native_child': {'parent_session': 'parent', 'child_session': 'child',
                                                       'tool_use_id': 'spawn', 'transcript_path': str(child)}}
        state = {'id': 'child-stop-run', 'host': 'claude', 'human': original, 'attempts': [attempt]}
        cancellation.register_attempt(self.root, state, attempt)
        cancellation.bind(self.root, attempt, 'child')
        # Retention is allowed before the pending Resume's final ordering check.
        cancellation.finished(self.root, attempt['id'])
        child.write_text(json.dumps({'type': 'user', 'isSidechain': True, 'sessionId': 'parent',
            'agentId': 'child', 'uuid': 'personal-stop', 'cwd': str(self.root), 'timestamp': stamp('03'),
            'message': {'content': [{'type': 'text', 'text': '[Request interrupted by user for tool use]'}]}})
            + '\n', newline='\n')
        metadata = {'stoppedByUser': True, 'toolUseId': 'spawn'}
        child.with_suffix('.meta.json').write_text(json.dumps(metadata), newline='\n')
        with patch('pathlib.Path.home', return_value=home):
            with self.assertRaisesRegex(Refused,'child Stop'):cancellation.guard(self.root,state=state)
            saved_child = child.read_text(); child.write_text('', newline='\n')
            with self.assertRaisesRegex(authority.Saving, 'Stop occurrence is still saving'):
                with cancellation.continuation(self.root, state, original | {'at': stamp('02')}):pass
            child.write_text(saved_child, newline='\n')
            for session, transcript in (('parent', parent), ('other', other)):
                answer = original | {'session': session, 'turn': 'resuming', 'prompt': 'Resume',
                                     'at': stamp('02'), 'transcript_path': str(transcript)}
                with self.subTest(session=session), self.assertRaisesRegex(Refused, 'stopped after this Resume answer'):
                    with cancellation.continuation(self.root, state, answer):pass
                with cancellation.continuation(self.root, state, answer | {'at': stamp('04')}):pass
            # A successful TaskStop, correlated to this child, settles old work.
            # Even a delayed marker/sidecar must not turn that cleanup into a human Stop.
            request = {'type': 'assistant', 'sessionId': 'parent', 'timestamp': stamp('02.500'),
                'message': {'content': [{'type': 'tool_use', 'id': 'cleanup', 'name': 'TaskStop',
                                        'input': {'task_id': 'child'}}]}}
            reply = {'type': 'user', 'sessionId': 'parent', 'timestamp': stamp('02.900'),
                'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'cleanup', 'is_error': False}]},
                'toolUseResult': {'task_id': 'child', 'task_type': 'local_agent'}}
            parent.write_text(json.dumps(request)+'\n'+json.dumps(reply)+'\n', newline='\n')
            with cancellation.continuation(self.root, state, answer):pass
            child.write_text('', newline='\n')
            with self.assertRaisesRegex(authority.Saving, 'Stop occurrence is still saving'):
                with cancellation.continuation(self.root, state, answer):pass
            child.write_text(saved_child, newline='\n')
            # Cleanup initiated after an already-observed personal Stop cannot erase it.
            request['timestamp'] = stamp('03.500'); reply['timestamp'] = stamp('03.900')
            parent.write_text(json.dumps(request)+'\n'+json.dumps(reply)+'\n', newline='\n')
            with self.assertRaisesRegex(Refused, 'stopped after this Resume answer'):
                with cancellation.continuation(self.root, state, answer):pass
            # Model-driven messaging/resumption cannot replace a later human Stop.
            for name, args in (('SendMessage', {'to': 'child', 'message': 'Send your handback'}),
                               ('Agent', {'resume': 'child', 'prompt': 'Send your handback'})):
                message = {'type': 'assistant', 'sessionId': 'parent', 'timestamp': stamp('04'),
                    'message': {'content': [{'type': 'tool_use', 'id': 'message', 'name': name, 'input': args}]}}
                acknowledgement = {'type': 'user', 'sessionId': 'parent', 'timestamp': stamp('05'),
                    'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'message'}]},
                    'toolUseResult': {'success': True, 'resumedAgentId': 'child'}}
                parent.write_text(json.dumps(message)+'\n'+json.dumps(acknowledgement)+'\n', newline='\n')
                with self.subTest(lifecycle=name), self.assertRaisesRegex(Refused, 'stopped after this Resume answer'):
                    with cancellation.continuation(self.root, state, answer):pass
                with cancellation.continuation(self.root, state, answer | {'at': stamp('06')}):pass
            # Cleanup is attributed to the lifecycle at the interruption, not a
            # later message; cleanup from an earlier lifecycle cannot hide a new Stop.
            request['timestamp'] = stamp('02.500'); reply['timestamp'] = stamp('02.600')
            parent.write_text(''.join(json.dumps(r)+'\n' for r in (request, reply, message, acknowledgement)), newline='\n')
            with cancellation.continuation(self.root, state, answer):pass
            message['timestamp'] = stamp('02.700'); acknowledgement['timestamp'] = stamp('02.800')
            parent.write_text(''.join(json.dumps(r)+'\n' for r in (request, reply, message, acknowledgement)), newline='\n')
            with self.assertRaisesRegex(Refused, 'stopped after this Resume answer'):
                with cancellation.continuation(self.root, state, answer):pass
            acknowledgement['message']['content'][0]['is_error'] = True
            parent.write_text(''.join(json.dumps(r)+'\n' for r in (request, reply, message, acknowledgement)), newline='\n')
            with cancellation.continuation(self.root, state, answer):pass
            parent.write_text('', newline='\n')
            child.with_suffix('.meta.json').write_text(json.dumps(metadata | {'toolUseId': 'foreign-spawn'}), newline='\n')
            with cancellation.continuation(self.root, state, answer):pass

    def test_stop_before_launch_requires_saved_stop_and_no_launch_evidence(self):
        self.approve()
        admitted = native.admit(self.root, 'assessment')
        attempt = load_run(self.root)[1]['attempts'][0]
        turn = load_run(self.root)[1]['human']['turn']
        cancellation.hook(self.root, 'codex', {
            'hook_event_name': 'Interrupt', 'session_id': 's', 'turn_id': turn})
        stopped = cancellation.interrupted(self.root, attempt=attempt['id'])
        self.assertIsNone(cancellation.unlaunched_stop(self.root, attempt, stopped))
        event = {'type': 'event_msg', 'timestamp': now(), 'payload': {
            'type': 'turn_aborted', 'turn_id': turn, 'reason': 'interrupted'}}
        self.parent_path.write_text(json.dumps(event) + '\n', newline='\n')
        self.assertIsNotNone(cancellation.unlaunched_stop(self.root, attempt, stopped))
        with patch('oh.authority.native_child', side_effect=authority.Saving('No launch exists')):
            native.resume(self.root, self.resume_choice())
        retained = load_run(self.root)[1]['attempts'][0]
        self.assertEqual(retained['outcome'], 'cancelled')
        self.assertNotIn('native_child', retained)
        # Even a failed or unresolved spawn defeats the "never launched" inference.
        with self.parent_path.open('a', newline='\n') as stream:
            stream.write(json.dumps({'type': 'response_item', 'timestamp': now(), 'payload': {
                'type': 'function_call', 'name': 'spawn_agent', 'call_id': 'uncertain',
                'arguments': json.dumps({'task_name': admitted['native_task_name']})}}) + '\n')
        self.assertIsNone(cancellation.unlaunched_stop(self.root, attempt, stopped))

    def test_finished_failed_launch_does_not_capture_an_unrelated_child(self):
        with patch.object(self, 'human', return_value={'host': 'claude', 'session': 's',
                         'turn': '1', 'prompt': 'approve', 'transcript_path': str(self.parent_path)}):
            self.approve()
        admitted = native.admit(self.root, 'assessment')
        def event(kind, **extra):
            return cancellation.hook(self.root, 'claude', {
                'hook_event_name': kind, 'session_id': 's', **extra})
        event('PreToolUse', tool_use_id='failed-launch', tool_name='Agent',
              tool_input={'prompt': admitted['request']})
        # A rejected PreToolUse can have a saved result without a failure callback.
        self.parent_path.write_text(json.dumps({'type': 'user', 'sessionId': 's',
            'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'failed-launch',
                                    'is_error': True, 'content': 'Launch rejected'}]}}) + '\n', newline='\n')
        self.native_results[admitted['id']] = {'status': 'failed', 'text': 'Native launch failed'}
        with patch('oh.authority.native_child', side_effect=authority.Saving('No child was launched')):
            native.retain(self.root, admitted['id'], {'tool_use_id': 'failed-launch'})
        event('SubagentStart', agent_id='unrelated-child')
        self.assertIsNone(cancellation._read(self.root)['attempts'][admitted['id']]['child'])
        self.assertEqual(event('PreToolUse', agent_id='unrelated-child', tool_name='Read',
                               tool_use_id='unrelated-read'), {})
        # A genuinely pending replacement still gets its native child attribution.
        replacement = native.admit(self.root, 'assessment')
        event('PreToolUse', tool_use_id='replacement-launch', tool_name='Agent',
              tool_input={'prompt': replacement['request']})
        event('SubagentStart', agent_id='replacement-child')
        self.assertEqual(cancellation._read(self.root)['attempts'][replacement['id']]['child'],
                         'replacement-child')

    def _rejected_launch_retry(self, host):
        with patch.object(self, 'human', return_value={'host': host, 'session': 's',
                         'turn': '1', 'prompt': 'approve', 'transcript_path': str(self.parent_path)}):
            self.approve()
        admitted = native.admit(self.root, 'assessment')
        before = load_run(self.root)[1]
        def event(kind, **extra):
            return cancellation.hook(self.root, host, {
                'hook_event_name': kind, 'session_id': 's', **extra})
        for use in ('rejected-launch', 'corrected-launch'):
            event('PreToolUse', tool_use_id=use, tool_name='Agent' if host == 'claude' else 'spawn_agent',
                  tool_input={'prompt': admitted['request']})
        child = Path(self.temp.name) / 'child.jsonl'
        child.write_text('', newline='\n')
        binding = {'child_session': 'worker', 'parent_session': 's', 'profile': admitted['profile'],
                   'transcript_path': str(child), 'record_hashes': ['native-spawn']}
        with patch('oh.authority.native_child', return_value=binding):
            native.bind(self.root, admitted['id'], {'child_session': 'worker'})
        event('PreToolUse', agent_id='worker', tool_use_id='worker-read', tool_name='Read')
        def result(use, **extra):
            if host == 'claude':
                return {'type': 'user', 'sessionId': 's', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': use, 'is_error': True}]}, **extra}
            return {'type': 'response_item', 'payload': {
                'type': 'function_call_output', 'call_id': use, 'output': 'Launch rejected'}}
        records = [result('unrelated-launch'), result('worker-read')]
        if host == 'claude':
            records += [result('rejected-launch', sessionId='another-parent'),
                        result('rejected-launch', isSidechain=True)]
        self.parent_path.write_text(''.join(json.dumps(r) + '\n' for r in records), newline='\n')
        self.native_results[admitted['id']] = {'status': 'completed', 'text': json.dumps({
            'difficulty': 'standard', 'rationale': 'Contained change'})}
        with self.assertRaisesRegex(Refused, 'still running'):
            native.retain(self.root, admitted['id'], {})
        self.assertNotIn('ended', cancellation._read(self.root)['tools']['rejected-launch'])
        # The parent's exact launch result settles the failed launch. The worker's
        # native outcome, not its ordinary Read callback, establishes handoff.
        with self.parent_path.open('a', newline='\n') as stream:
            stream.write(json.dumps(result('rejected-launch')) + '\n')
        self.assertEqual(native.retain(self.root, admitted['id'], {})['outcome'],'assessed')
        tools = cancellation._read(self.root)['tools']
        self.assertEqual(tools['rejected-launch']['completion_source'], 'native-parent-record')
        self.assertNotIn('worker-read', tools)
        event('PostToolUse', agent_id='worker', tool_use_id='worker-read')
        self.assertEqual(native.retain(self.root, admitted['id'], {})['outcome'], 'assessed')
        native.retain(self.root, admitted['id'], {})  # Recovery remains idempotent.
        after = load_run(self.root)[1]
        for key in ('granted', 'scope_id', 'config', 'decisions'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(len(after['attempts']), 1)

    def test_claude_rejected_launch_retry_settles_without_callback(self):
        self._rejected_launch_retry('claude')

    def test_codex_rejected_launch_retry_settles_without_callback(self):
        self._rejected_launch_retry('codex')

    def test_rejected_child_retention_requires_owned_cleanup_without_binding_its_work(self):
        self.approve()
        admitted = native.admit(self.root, 'assessment')
        before = load_run(self.root)[1]
        child = Path(self.temp.name) / 'rejected-child.jsonl'
        child.write_text('', newline='\n')
        identified = {'child_session': 'rejected-child', 'parent_session': 's',
                      'transcript_path': str(child), 'profile': admitted['profile']}
        self.native_results[admitted['id']] = {
            'status': 'binding_failed', 'terminal_status': 'interrupted',
            'text': 'Interrupted after admission was refused.', 'rejected_child': identified,
            'binding_issues': ['Native spawn omitted its explicit profile.']}
        with cancellation._edit(self.root) as value:
            value['tools']['admission-read'] = {'attempt': admitted['id'], 'kind': 'tool',
                'name': 'OH helper', 'helper': 'admission', 'started': now()}
            value['commands']['owned'] = {'attempt': admitted['id'], 'started': now()}
        def result(session):
            return {'type': 'event_msg', 'payload': {'type': 'item_completed',
                'thread_id': session, 'item': {'type': 'CommandExecution',
                    'id': 'admission-read', 'status': 'failed', 'exit_code': 2}}}
        with patch('oh.authority.native_child', side_effect=Refused('Explicit profile missing')):
            child.write_text(json.dumps(result('another-child')) + '\n', newline='\n')
            with self.assertRaisesRegex(Refused, 'still running'):
                native.retain(self.root, admitted['id'], {})
            self.assertNotIn('ended', cancellation._read(self.root)['tools']['admission-read'])
            child.write_text(json.dumps(result('rejected-child')) + '\n', newline='\n')
            with self.assertRaisesRegex(Refused, 'still running'):
                native.retain(self.root, admitted['id'], {})
            self.assertNotIn('ended',cancellation._read(self.root)['tools']['admission-read'])
            # Native helper completion never substitutes for owned-process cleanup.
            with cancellation._edit(self.root) as value:
                value['commands']['owned'].update(ended=now(), returncode=130)
            retained = native.retain(self.root, admitted['id'], {})
            self.assertEqual(retained['outcome'], 'binding_failed')
            self.assertNotIn('native_child', retained)
            native.retain(self.root, admitted['id'], {})
        after = load_run(self.root)[1]
        for key in ('granted', 'scope_id', 'config', 'decisions'):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after['done'], [])

    def test_two_resume_claimants_do_not_both_take_ownership(self):
        self.approve()
        self.launch()
        self.stop()
        self.native_results[self.attempt] = {'status': 'cancelled', 'text': ''}
        answers = [self.resume_choice(session=session, at=now()) for session in ('first', 'second')]
        barrier = threading.Barrier(2)
        outcomes = []
        def resume(answer):
            barrier.wait()
            try:
                native.resume(self.root, answer)
                outcomes.append(('accepted', answer['session']))
            except Refused as exc:
                outcomes.append(('refused', str(exc)))
        threads = [threading.Thread(target=resume, args=(answer,)) for answer in answers]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=15)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(result[0] for result in outcomes), ['accepted', 'refused'])
        winner = next(result[1] for result in outcomes if result[0] == 'accepted')
        self.assertEqual(load_run(self.root)[1]['human']['session'], winner)


if __name__ == '__main__':
    unittest.main()
