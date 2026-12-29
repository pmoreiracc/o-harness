"""Planning artifacts use native agents and retain human approval independently of review."""
import unittest
from pathlib import Path
from . import native, plans
from .config import change
from .storage import Refused
from .workflow import load_run
from .test_fixtures_workflow import NativeFixture
from .test_fixtures_plans import BODY
from .authority import coordinator


class PlanningTest(NativeFixture,unittest.TestCase):
    def planning(self,workflow,location,request=None,before=None,locator=None):
        change(self.root,'plans.private_folder',str(Path(self.temp.name)/'plans'))
        change(self.root,'plans.location',location)
        self.where=plans.layout(self.root)
        plans.start_roadmap(self.where,'Fixture');plans.add_milestone(self.root,self.where,'M1','First','It works')
        plans.add_initiative(self.root,self.where,'M1','auth','Sign-in',[])
        if before:before()
        if location=='repo':self.git('add','.');self.git('commit','-qm','planning context')
        manifest={'tasks':[{'id':workflow,'title':'Plan the sign-in flow','instructions':'Write the requested bounded plan.'}]}
        prompt=request or ('Plan the sign-in flow.' if workflow=='design' else 'Propose the sign-in flow.')
        return native.prepare_scope(self.root,manifest,workflow=workflow,human=locator or self.human(prompt))

    def test_initial_request_continues_after_exact_plan_location_answer(self):
        from . import decisions, entry
        from .config import load
        from .storage import now
        from unittest.mock import patch

        change(self.root,'plans.location','ask')
        change(self.root,'plans.private_folder',str(Path(self.temp.name)/'plans'))
        request=self.human('/oh-propose a new account area')
        gate=decisions.prepare(self.root,'setup-plans',request=request)
        with self.assertRaisesRegex(Refused,'Bind the actual plan location'):
            entry.request_source(self.root,request,gate['decision'])
        cancellation=self.offered_answer(gate,'Cancel')
        self.assertEqual(native.decision(self.root,'setup-plans',cancellation),{'cancelled':True})
        self.assertEqual(load(self.root)['plans']['location'],'ask')
        answer=self.offered_answer(gate,gate['options'][1],via='typed')
        interrupted=answer|{'prepared_offer':{'decision':gate['decision'],'exchange_at':now()}}
        with self.assertRaisesRegex(Refused,'Newer input'):
            native.decision(self.root,'setup-plans',interrupted)
        from .storage import project
        owner=project(self.root)
        private=plans.private_base(str(Path(self.temp.name)/'plans'),owner.get('private_plans_name',owner['name']))
        self.assertIn(str(self.root),gate['question'])
        self.assertIn(str(private),gate['question'])
        shown='\n'.join([gate['question'],*gate['options']])
        answer=answer|{'question':shown,'question_context':[{'text':shown,'at':answer['question_at']}]}
        self.assertEqual(native.decision(self.root,'setup-plans',answer)['location'],'private')
        self.assertEqual(native.decision(self.root,'setup-plans',answer)['after'],gate['decision'])
        original_native = native.authority.native_human
        def newer_input(root, locator, **kwargs):
            if locator==answer:raise native.authority.Expired('Newer input')
            return original_native(root, locator, **kwargs)
        with patch('oh.authority.native_human',side_effect=newer_input):
            with self.assertRaisesRegex(Refused,'Newer input'):
                entry.request_source(self.root,request,gate['decision'])
        scope=native.prepare_scope(self.root,{'tasks':[{'id':'propose','title':'Account area','instructions':'Assess the idea.'}]},
                                   workflow='propose',human=request,after=gate['decision'])
        self.assertTrue(scope['approved'])
        _,state=load_run(self.root)
        self.assertEqual(state['plans']['location'],'private')
        self.assertEqual(state['entry_prerequisite'],gate['decision'])
        self.assertEqual(state['attempts'],[])

    def test_incomplete_plan_setup_question_can_be_corrected_without_reentering(self):
        from . import authority, decisions, entry
        from .config import load
        from .storage import now

        change(self.root,'plans.location','ask')
        change(self.root,'plans.private_folder',str(Path(self.temp.name)/'plans'))
        request=self.human('/oh-propose a new account area')
        gate=decisions.prepare(self.root,'setup-plans',request=request)
        initial=self.offered_answer(gate,gate['options'][1])
        initial=initial|{'question':'Where should these plans be kept?', 'question_context':[]}
        reply=native.decision(self.root,'setup-plans',initial)
        corrected=reply['retry']
        self.assertNotEqual(corrected['decision'],gate['decision'])
        self.assertEqual(load(self.root)['plans']['location'],'ask')
        with self.assertRaisesRegex(Refused,'Bind the actual plan location'):
            entry.request_source(self.root,request,corrected['decision'])

        recorded={'type':'event_msg','timestamp':now(),'payload':{'type':'item_completed','thread_id':request['session'],'item':{
            'type':'McpToolCall','server':'o-harness','tool':'decision','status':'completed','result':reply}}}
        prepared=authority._offered(recorded,'codex',request['session'])
        self.assertEqual(prepared['decision'],corrected['decision'])
        answer=self.offered_answer(corrected,corrected['options'][1],prepared_offer=prepared)
        intervening=answer|{'prepared_offer':{'decision':corrected['decision'],'exchange_at':now()}}
        with self.assertRaisesRegex(Refused,'Newer input'):
            native.decision(self.root,'setup-plans',intervening)
        result=native.decision(self.root,'setup-plans',answer)
        self.assertEqual(result,{'location':'private','after':corrected['decision']})
        original=entry.request_source(self.root,request,result['after'])
        self.assertEqual(original['prompt'],request['prompt'])
        self.assertEqual(original['prerequisite_human']['prompt'],corrected['options'][1])

    def test_design_restart_preserves_old_draft_and_resumes_authoring_from_base(self):
        from . import decisions, workspace
        self.planning('design','repo',request='/oh-design auth')
        self.git('update-ref','refs/remotes/origin/main','HEAD')
        base=self.git('rev-parse','origin/main')
        original=self.git('branch','--show-current')
        draft=self.root/'wip.md'
        self.finish_attempt('analysis',{'summary':'Wrote a draft.'},edit=lambda:draft.write_text('first draft'))
        gate=decisions.prepare(self.root,'resume')
        self.assertEqual(list(gate['actions'].values()),['resume','restart','stop'])
        answer=self.offered_answer(gate,'Start fresh')
        result=native.decision(self.root,'restart',answer)
        self.assertEqual(result['continuation']['phase'],'authoring')
        self.assertTrue(result['attempts'][0]['superseded'])
        self.assertEqual(self.git('rev-parse','HEAD'),base)
        self.assertFalse(draft.exists())
        native.decision(self.root,'restart',answer)
        workspace.switch(self.root,original)
        self.assertEqual(draft.read_text(),'first draft')

    def test_planning_restart_refuses_a_changed_base_before_switching(self):
        from . import decisions
        self.planning('design','repo',request='/oh-design auth')
        original=self.git('branch','--show-current')
        gate=decisions.prepare(self.root,'resume')
        self.git('update-ref','refs/remotes/origin/main','HEAD')
        with self.assertRaisesRegex(Refused,'restart base changed'):
            native.decision(self.root,'restart',self.offered_answer(gate,'Start fresh'))
        self.assertEqual(self.git('branch','--show-current'),original)
        self.assertEqual(load_run(self.root)[1]['attempts'],[])

    def test_private_proposal_restart_requires_a_new_preview_approval(self):
        from . import decisions
        self.planning('propose','private')
        author=self.finish_attempt('analysis',{'summary':'Propose sign-in.'})
        preview=decisions.prepare(self.root,'approve-proposal',attempt=author['id'])
        native.decision(self.root,'approve-proposal',self.offered_answer(preview,preview['options'][0]),attempt=author['id'])
        self.reviewed()
        gate=decisions.prepare(self.root,'resume')
        restarted=native.decision(self.root,'restart',self.offered_answer(gate,'Start fresh'))
        self.assertEqual(restarted['reviews_used'],1)
        self.assertFalse(load_run(self.root)[1].get('proposal_answers'))
        self.finish_attempt('analysis',{'summary':'New proposal.'})
        self.assertEqual(native.select(self.root)['continuation']['pending_decision'],'proposal_approval')

    def test_unapproved_proposal_preview_can_start_fresh_on_reentry(self):
        from . import decisions
        self.planning('propose','private')
        author=self.finish_attempt('analysis',{'summary':'Propose sign-in.'})
        preview=decisions.prepare(self.root,'approve-proposal',attempt=author['id'])
        self.assertIn('Start fresh',native.saved_work(self.root)['next'])
        gate=decisions.prepare(self.root,'resume')
        self.assertEqual(list(gate['actions'].values()),['resume','restart','stop'])
        restarted=native.decision(self.root,'restart',self.offered_answer(gate,'Start fresh'))
        self.assertEqual(restarted['continuation']['phase'],'authoring')
        self.assertTrue(load_run(self.root)[1]['attempts'][0]['superseded'])
        with self.assertRaises(Refused):
            native.decision(self.root,'approve-proposal',self.offered_answer(preview,preview['options'][0]),attempt=author['id'])

    def test_review_restart_preserves_uncommitted_subject(self):
        from . import decisions
        path=self.root/'uncommitted.txt'
        path.write_text('review these bytes')
        run=native.review(self.root,'changes',self.human('Review my changes.'))
        original=load_run(self.root,run['id'])[1]
        self.git('switch','-c','unrelated')
        gate=decisions.prepare(self.root,'resume',run=run['id'])
        result=native.decision(self.root,'restart',self.offered_answer(gate,'Start fresh'),run=run['id'])
        self.assertEqual(result['run'],run['id'])
        self.assertEqual(result['continuation']['phase'],'review')
        self.assertEqual(load_run(self.root,run['id'])[1]['standalone_artifact'],original['standalone_artifact'])
        self.assertEqual(path.read_text(),'review these bytes')
        self.assertEqual(self.git('branch','--show-current'),'unrelated')
        result=self.finish_attempt('review',{'verdict':'findings','findings':[
            {'severity':'concern','description':'The manual edit has an optional improvement.'}]})
        self.assertEqual(result['outcome'],'needs_resolution')
        self.assertIsNone(native.select(self.root)['continuation']['pending_decision'])
        with self.assertRaisesRegex(Refused,'Standalone review'):
            decisions.prepare(self.root,'accept-concerns',attempt=result['id'])

    def test_design_drafting_continues_after_a_native_product_reply(self):
        import json
        from unittest.mock import patch
        from . import authority
        from .storage import now

        session = 'design-parent'
        request = '$oh-design auth'
        home = Path(self.temp.name) / 'codex'
        transcript = home / 'sessions' / (session + '.jsonl')
        transcript.parent.mkdir(parents=True)

        def record(value):
            with transcript.open('a', encoding='utf-8', newline='\n') as stream:
                stream.write(json.dumps(value) + '\n')

        def message(turn, text):
            record({'type': 'event_msg', 'timestamp': now(), 'payload': {
                'type': 'user_message', 'turn_id': turn, 'message': text}})
        record({'type': 'session_meta', 'payload': {
            'id': session, 'source': 'cli', 'cwd': str(self.root)}})
        message('1', request)
        original = {'host': 'codex', 'session': session, 'turn': '1', 'prompt': request,
                    'transcript_path': str(transcript)}
        with patch.dict('os.environ', {'CODEX_HOME': str(home), 'CODEX_THREAD_ID': session}), \
                patch('oh.authority.native_human', side_effect=self.native_human_original), \
                patch('oh.authority.coordinator', wraps=coordinator):
            started = self.planning('design', 'private', request=request, locator=original)
            self.assertEqual(load_run(self.root)[1]['attempts'], [])

            message('2', 'Use a passkey.')
            with self.assertRaises(authority.Expired):
                authority.native_human(self.root, original)

            author = native.admit(self.root, 'analysis')
            journal, state = load_run(self.root)
            self.assertEqual(state['id'], started['run'])
            self.assertEqual(state['attempts'][0]['id'], author['id'])
            self.assertEqual(state['design'], 'auth')
            self.assertEqual(state['human']['prompt'], request)
            self.assertEqual(len(state['attempts']), 1)
            self.assertEqual([entry['kind'] for entry in journal.records()].count('grant'), 1)

    def test_private_design_requires_human_approval_of_the_exact_reviewed_artifacts(self):
        self.planning('design','private',request='/oh-design auth');head=self.git('rev-parse','HEAD')
        with self.assertRaises(Refused):native.admit(self.root,'assessment')
        def write_plan():
            number,path=plans.write_design(self.root,self.where,'auth','Sign-in',BODY,'draft')
            plans.claim(self.root,self.where,'auth',number);self.document=Path(path)
        self.finish_attempt('analysis',{'summary':'Wrote the bounded design.'},edit=write_plan)
        outside={'severity':'scope','description':'Add a separate sign-out task later.','family':'signout','path':''}
        review=self.reviewed({'verdict':'scope','summary':'The bounded design is ready; retain a future task.','findings':[outside]})
        from .scope import track,followups
        self.assertEqual(track(self.root,review['id'])['destination'],{'saved':True})
        self.assertEqual(followups(load_run(self.root)[1])[0]['findings'],[outside])
        self.assertEqual(native.select(self.root)['continuation']['pending_decision'],'private_approval')
        with self.assertRaises(Refused):native.complete(self.root,review['id'])
        original=self.document.read_text();self.document.write_text(original+'\nChanged after review.\n',newline='\n')
        with self.assertRaises(Refused):
            native.decision(self.root,'approve-private',self.human('approve'),attempt=review['id'])
        self.document.write_text(original,newline='\n')
        native.decision(self.root,'approve-private',self.human('approve'),attempt=review['id'])
        native.complete(self.root,review['id'])
        completed=load_run(self.root)[1]
        records=load_run(self.root)[0].records()
        again=native.prepare_scope(self.root,{'tasks':[]},workflow='design',human=self.human('/oh-design auth'))
        self.assertEqual(again['run'],completed['id'])
        self.assertEqual(again['continuation']['phase'],'finished')
        self.assertEqual(load_run(self.root)[0].records(),records)
        self.assertEqual(self.git('rev-parse','HEAD'),head)
        self.assertEqual(self.git('status','--porcelain'),'')
        self.assertEqual(load_run(self.root)[1]['done'],['design'])
        self.assertTrue(review['artifacts'])
        self.assertEqual(self.document.read_text(),original)
        self.assertEqual(plans.approval(self.root,self.where,'0001'),'approved')
        from .delivery import selection
        selected,_=selection(self.root,'0001',claim=False)
        self.assertTrue(selected['tasks'])

    def test_private_design_repair_to_draft_cannot_complete_until_reviewed_and_accepted_ready(self):
        self.planning('design','private',request='/oh-design auth')
        with self.assertRaisesRegex(Refused,'design linked from its initiative'):
            native.candidate(self.root)
        self.assertEqual(load_run(self.root)[1]['done'],[])
        number,path=plans.write_design(self.root,self.where,'auth','Sign-in',BODY,'draft')
        plans.claim(self.root,self.where,'auth',number);document=Path(path)
        self.finish_attempt('analysis',{'summary':'Wrote the design.'})
        first=self.reviewed({'verdict':'blocking','summary':'Revert premature approval.',
            'findings':[{'severity':'blocking','family':'provisional-status','description':'Revert status to draft.'}]})
        self.finish_attempt('analysis',{'summary':'Reverted the provisional status.'},
            edit=lambda:document.write_text(document.read_text().replace('status: approved','status: draft'),newline='\n'))
        # Reproduce the old failure: repair verifies/reviews draft bytes without
        # preparing a new candidate; actual acceptance still must not finish it.
        native.verify(self.root)
        draft_review=self.finish_attempt('review',{'verdict':'clean','summary':'Reviewed the draft.','findings':[]})
        native.decision(self.root,'approve-private',self.human('approve'),attempt=draft_review['id'])
        accepted=document.read_bytes()
        with self.assertRaisesRegex(Refused,'run candidate and verify'):
            native.complete(self.root,draft_review['id'])
        self.assertEqual(document.read_bytes(),accepted)
        self.assertEqual(load_run(self.root)[1]['done'],[])
        self.assertEqual(plans.approval(self.root,self.where,number),'draft')
        self.assertFalse(plans.approvals_file(self.root).exists())
        # Ordinary recovery preserves history and finite allowance; only a new
        # exact review and real acceptance allow the prepared bytes to complete.
        ready=self.reviewed()
        with self.assertRaisesRegex(Refused,'human must approve'):
            native.complete(self.root,ready['id'])
        native.decision(self.root,'approve-private',self.human('approve'),attempt=ready['id'])
        accepted=document.read_bytes()
        native.complete(self.root,ready['id'])
        self.assertEqual(document.read_bytes(),accepted)
        self.assertEqual(plans.approval(self.root,self.where,number),'approved')
        from .delivery import selection
        self.assertTrue(selection(self.root,number,claim=False)[0]['tasks'])
        state=load_run(self.root)[1]
        self.assertEqual(state['done'],['design'])
        self.assertEqual([a['id'] for a in state['attempts'] if a['role']=='review'],[first['id'],draft_review['id'],ready['id']])

    def test_private_existing_draft_can_be_accepted_without_unrelated_rewrites(self):
        def existing():
            plans.add_initiative(self.root,self.where,'M1','search','Search notes',[])
            other,_=plans.write_design(self.root,self.where,'search','Search',BODY,'draft')
            plans.claim(self.root,self.where,'search',other)
            number,path=plans.write_design(self.root,self.where,'auth','Sign-in',BODY,'draft')
            plans.claim(self.root,self.where,'auth',number);self.document=Path(path)
        self.planning('design','private',request='/oh-design auth',before=existing)
        original=self.document.read_text()
        self.finish_attempt('analysis',{'summary':'Preserved the existing design.'})
        review=self.reviewed()
        self.assertEqual(self.document.read_text(),original.replace('status: draft','status: approved'))
        from . import decisions
        gate=decisions.prepare(self.root,'approve-private',attempt=review['id'])
        self.assertIn(f'(<{self.document.as_posix()}>)',gate['disclosure'])
        native.decision(self.root,'approve-private',self.offered_answer(gate,gate['options'][0]),attempt=review['id'])
        accepted=self.document.read_bytes()
        native.complete(self.root,review['id'])
        self.assertEqual(self.document.read_bytes(),accepted)
        self.assertEqual(plans.approval(self.root,self.where,'0002'),'approved')
        from .delivery import selection
        self.assertTrue(selection(self.root,'0002',claim=False)[0]['tasks'])

    def test_improvement_recommendation_finishes_without_approval_or_writes(self):
        from . import decisions

        self.planning('propose','repo')
        base=self.git('rev-parse','HEAD')
        attempt=self.finish_attempt('analysis','Proposal route: improvement\nTighten the existing sign-in check.')
        self.assertEqual(attempt['proposal_route'],'improvement')
        self.assertEqual(native.select(self.root)['continuation']['phase'],'finished')
        state=load_run(self.root)[1]
        self.assertEqual(state['status'],'completed')
        self.assertEqual(state['done'],[])
        self.assertFalse(state.get('proposal_answers'))
        self.assertEqual(self.git('rev-parse','HEAD'),base)
        self.assertEqual(self.git('status','--porcelain'),'')
        with self.assertRaisesRegex(Refused,'no plan additions'):
            decisions.prepare(self.root,'approve-proposal',attempt=attempt['id'])

    def test_unclear_proposal_requests_clarification_without_approval(self):
        from . import decisions

        self.planning('propose','private')
        attempt=self.finish_attempt('analysis',{'route':'unclear','summary':'Should this cover existing accounts?'})
        continuation=native.select(self.root)['continuation']
        self.assertEqual(continuation['phase'],'proposal_clarification')
        self.assertIsNone(continuation['pending_decision'])
        with self.assertRaisesRegex(Refused,'no plan additions'):
            decisions.prepare(self.root,'approve-proposal',attempt=attempt['id'])

    def test_typed_proposal_reply_requires_current_full_preview(self):
        from . import decisions
        from .storage import checkout_file

        self.planning('propose','private')
        addition='Add the search initiative to milestone M1 in the private roadmap with no dependencies.'
        evidence='The exact prospective roadmap passed document validation.'
        preview=f'{addition}\n\n{evidence}'
        author=self.finish_attempt('analysis',{'route':'roadmap','preview':preview,'summary':'Add search.'})
        gate=decisions.prepare(self.root,'approve-proposal',attempt=author['id'])
        answer=self.offered_answer(gate,gate['options'][0],via='typed')
        displayed=gate['disclosure']
        self.assertIn(gate['question'],displayed)
        for option in gate['options']:
            self.assertIn(option,displayed)
        answer=answer|{'question':displayed,'question_context':[{'text':displayed,'at':answer['question_at']}]}
        short=displayed.replace(evidence,'The checks passed.')
        abbreviated=answer|{'question':short,'question_context':[{'text':short,'at':answer['question_at']}]}
        with self.assertRaisesRegex(Refused,'complete current proposal'):
            native.decision(self.root,'approve-proposal',abbreviated,attempt=author['id'])
        self.assertFalse(load_run(self.root)[1].get('proposal_answers'))
        # Another menu can replace the last hint. The exact native offer still binds.
        checkout_file(self.root,'oh-recovery-menu.json').unlink()
        answer.pop('decision')
        native.decision(self.root,'approve-proposal',answer,attempt=author['id'])
        state=load_run(self.root)[1]
        self.assertEqual([a['attempt'] for a in state['proposal_answers']],[author['id']])
        self.assertEqual(state['done'],[])

    def test_proposal_approval_does_not_replace_review_or_grant_product_implementation(self):
        self.planning('propose','repo')
        author=self.finish_attempt('analysis',{'summary':'Propose a search initiative in the first milestone.'})
        from . import decisions
        gate=decisions.prepare(self.root,'approve-proposal',attempt=author['id'])
        preview=Path(author['evidence'])/'report.md'
        self.assertIn(f'(<{preview.as_posix()}>)',gate['disclosure'])
        self.assertIn('Propose a search initiative',preview.read_text(encoding='utf-8'))
        answer=self.offered_answer(gate,'Apply proposal')
        answer.update(question='Apply the sign-in proposal to M1?',question_options=['Cancel','Apply proposal'])
        # The first real answer can recover its own native preparation without
        # asking again or requiring an internal result.json path in the question.
        answer.pop('decision')
        native.decision(self.root,'approve-proposal',answer,attempt=author['id'])
        plans.add_initiative(self.root,self.where,'M1','search','Search notes',[])
        # An overnight checkpoint after intake must be included in the next review.
        self.git('add','.');self.git('commit','-qm','WIP checkpoint')
        checkpoint=self.git('rev-parse','HEAD')
        native.candidate(self.root);native.verify(self.root)
        self.assertEqual(load_run(self.root)[1]['done'],[])
        review=self.finish_attempt('review',{'verdict':'clean','summary':'Reviewed the approved addition.','findings':[]})
        completed=native.complete(self.root,review['id'])
        self.assertEqual(completed['continuation']['pending_decision'],'publication')
        from .storage import read_json
        packet=read_json(Path(review['evidence'])/'task-context.json')
        self.assertIn(checkpoint,packet['included_original_work']['covers'])
        self.assertIn(checkpoint,load_run(self.root)[1]['commit_intents']['propose']['publication']['covers'])
        self.git('remote','add','origin','https://github.com/example/product.git')
        native.decision(self.root,'publish',self.human('publish',question='Publish work to example/product?'))
        from .publication import render
        self.assertIn(checkpoint,render(self.root))
        self.assertIn('Search notes',self.git('show','HEAD:docs/roadmap.md'))
        self.assertEqual(load_run(self.root)[1]['done'],['propose'])

    def test_design_reentry_preserves_draft_and_scope_before_preparation(self):
        first=self.planning('design','private',request='/oh-design auth')
        journal,before=load_run(self.root)
        draft=Path(self.where['designs'])/'0001-auth.md'
        draft.parent.mkdir(parents=True,exist_ok=True)
        draft.write_text('Human-edited unfinished draft.\n',newline='\n')
        admitted=native.admit(self.root,'analysis')
        native.bind(self.root,admitted['id'],{'child_session':'old-author'})
        native.decision(self.root,'pause',self.human('pause'))
        from .storage import now
        request=self.human('/o-harness:oh-design auth',session='new-parent',host='claude',at=now())
        manifest={'tasks':[{'id':'replacement','title':'Do not restart','instructions':'This must not replace the saved scope.'}]}
        scopes=list((journal.path.parent.parent/'scopes').iterdir())
        discovered=native.prepare_scope(self.root,manifest,workflow='design',human=request)
        self.assertTrue(discovered['resume_required'])
        choice=self.resume_choice(session='new-parent',host='claude',at=now())
        from unittest.mock import patch
        from .authority import Saving
        with patch('oh.authority.native_result',side_effect=Saving('Result still saving')),self.assertRaisesRegex(Refused,'tool guard'):
            native.resume(self.root,choice,run=first['run'])
        # Host terminal evidence arrives after the valid human command. Keep that
        # command while settling the old author instead of asking for it again.
        self.native_results[admitted['id']]={'text':'{"summary":"Retained the interrupted draft."}','status':'completed'}
        before=load_run(self.root)[1]
        self.assertTrue(native.prepare_scope(self.root,manifest,workflow='design',human=request)['resume_required'])
        self.assertEqual(load_run(self.root)[1]['human'],before['human'])
        resumed=native.resume(self.root,choice,run=first['run'])
        self.assertEqual(resumed['run'],first['run'])
        self.assertEqual(list((journal.path.parent.parent/'scopes').iterdir()),scopes)
        self.assertEqual(draft.read_text(),'Human-edited unfinished draft.\n')
        after=load_run(self.root)[1]
        for key in ('scope_id','tasks','config','granted'):self.assertEqual(after[key],before[key])
        self.assertEqual(after['attempts'][0]['id'],before['attempts'][0]['id'])
        self.assertTrue(after['attempts'][0]['finished'])
        records=journal.records()
        self.assertEqual(native.resume(self.root,choice,run=first['run'])['run'],first['run'])
        self.assertEqual(journal.records(),records)
        for prompt in ('/oh-design','/oh-design other'):
            with self.assertRaises(Refused):native.resume(self.root,self.human(prompt),run=first['run'])
        with self.assertRaises(Refused):native.prepare_scope(self.root,manifest|{'design':'other'},workflow='design',human=self.human('/oh-design auth'))

    def test_proposal_reentry_keeps_preview_and_does_not_approve_additions(self):
        self.planning('propose','repo')
        author=self.finish_attempt('analysis',{'summary':'The proposal preview still needs a human decision.'})
        journal,before=load_run(self.root);records=journal.records()
        facts=native.saved_work(self.root)['saved_work'][0]
        self.assertEqual(facts['phase'],'analysis_result')
        self.assertEqual(facts['pending_decision'],'proposal_approval')
        self.assertEqual(journal.records(),records)
        with self.assertRaises(Refused):native.resume(self.root,self.human('/oh-propose improve sign-in',session='new-parent'),run=before['id'])
        native.resume(self.root,self.resume_choice(session='new-parent'),run=before['id'])
        after=load_run(self.root)[1]
        for key in ('scope_id','tasks','config','granted','attempts'):self.assertEqual(after[key],before[key])
        self.assertFalse(after.get('proposal_answers'))
        self.assertEqual(after['attempts'][-1]['id'],author['id'])
