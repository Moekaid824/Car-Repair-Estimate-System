import io, json, sqlite3, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from ai_settings import AIManager, AIError, provider_request

class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'test.db'; self.calls=[]
        self.manager=AIManager(lambda:self.path,lambda:'SECRET_DO_NOT_LOG','gemini-2.5-flash',self.ok); self.manager.init()
    def tearDown(self): self.tmp.cleanup()
    def ok(self,key,model,prompt,images,structured):
        self.calls.append(model); return '{"ok":true}' if structured else 'OK'
    def test_default_and_limit(self):
        self.assertEqual(self.manager.settings()['mode'],'economy'); self.assertEqual(self.manager.settings()['model'],'gemini-2.5-flash')
        for _ in range(4): self.manager.generate('PRIVATE_PROMPT',action='test')
        with self.assertRaises(AIError) as e: self.manager.generate('PRIVATE_PROMPT')
        self.assertEqual(e.exception.code,429); self.assertEqual(len(self.calls),4)
        self.assertEqual(self.manager.dashboard()[0]['attempts'],4)
        self.assertNotIn(b'SECRET_DO_NOT_LOG',self.path.read_bytes()); self.assertNotIn(b'PRIVATE_PROMPT',self.path.read_bytes())
    def test_fallback_and_cooldown(self):
        def bad_then_ok(key,model,prompt,images,structured):
            self.calls.append(model)
            if model=='gemini-2.5-flash': raise AIError(429,'quota',75)
            return 'OK'
        self.manager.transport=bad_then_ok
        self.manager.save('gemini-2.5-flash','economy','gemini-2.5-flash-lite',False)
        self.assertEqual(self.manager.generate('hello')[1],'gemini-2.5-flash-lite'); self.assertEqual(len(self.calls),2)
        self.assertEqual(self.manager.generate('hello')[1],'gemini-2.5-flash-lite'); self.assertEqual(len(self.calls),3)
        self.assertGreaterEqual(self.manager.dashboard()[2][0]['seconds'],74)
        with self.assertRaises(AIError): self.manager.generate('hello',allow_fallback=False)
        self.assertEqual(len(self.calls),3)
    def test_permission_no_fallback(self):
        def denied(key,model,*args): self.calls.append(model); raise AIError(403,'denied')
        self.manager.transport=denied;self.manager.save('gemini-2.5-flash','advanced','gemini-2.5-flash-lite',False)
        with self.assertRaises(AIError): self.manager.generate('hello')
        self.assertEqual(len(self.calls),1)
    def test_invalid_json(self):
        self.manager.transport=lambda *args:'not JSON'
        with self.assertRaises(AIError): self.manager.generate('hello',structured=True)
        self.assertEqual(self.manager.dashboard()[0]['failures'],1)
    def test_cache_opt_in_and_expiry(self):
        self.manager.put_cache('x',{'test':True});self.assertIsNone(self.manager.get_cache('x'))
        self.manager.save('gemini-2.5-flash','economy','',True)
        self.manager.put_cache('x',{'test':True});self.assertEqual(self.manager.get_cache('x'),{'test':True})
        with self.manager.db() as db: db.execute('UPDATE ai_photo_cache SET created=0')
        self.assertIsNone(self.manager.get_cache('x'))
        self.manager.put_cache('x',{'test':True});self.manager.clear_cache();self.assertIsNone(self.manager.get_cache('x'))
    def test_rest_payload(self):
        class Fake:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,n): return b'{"candidates":[{"content":{"parts":[{"text":"secret thought","thought":true},{"text":"OK"}]}}]}'
        class Opener:
            def open(self,request,timeout):
                assert timeout==120 and 'SECRET' not in request.full_url
                assert request.get_header('X-goog-api-key')=='SECRET'
                data=json.loads(request.data); assert data['contents'][0]['parts'][1]['inline_data']['data']=='YWJj'
                assert data['generationConfig']['responseMimeType']=='application/json';return Fake()
        with patch('ai_settings.urllib.request.build_opener',return_value=Opener()):
            self.assertEqual(provider_request('SECRET','gemini-2.5-flash','notes',[b'abc'],True),'OK')
    def test_rate_error_redaction(self):
        class Opener:
            def open(self,*args,**kwargs): raise urllib.error.HTTPError('https://example.com',429,'SECRET',{'Retry-After':'45'},io.BytesIO(b'{"error":{"message":"SECRET","details":[{"retryDelay":"80s"}]}}'))
        with patch('ai_settings.urllib.request.build_opener',return_value=Opener()):
            with self.assertRaises(AIError) as e: provider_request('SECRET','gemini-2.5-flash','notes')
            self.assertEqual(e.exception.code,429);self.assertEqual(e.exception.retry_after,81); self.assertNotIn('SECRET',str(e.exception))

if __name__=='__main__': unittest.main(verbosity=2)
