"""Local Gemini configuration, bounded requests, and opt-in short-lived photo cache.
No API keys, prompts, images or provider error bodies are stored in request logs.
"""
import base64
import hashlib
import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone

MODELS = ('gemini-2.5-flash', 'gemini-2.5-flash-lite', 'gemini-3.5-flash', 'gemini-3.5-flash-lite', 'gemini-3.6-flash', 'gemini-3.8-flash')
MODEL_PATTERN = re.compile(r'gemini-[a-z0-9][a-z0-9.-]{0,75}')
CACHE_TTL = 86400
MAX_CACHE = 30
LOCK = threading.Lock()

class AIError(Exception):
    def __init__(self, code, hint, retry_after=0):
        super().__init__(hint)
        self.code = code
        self.hint = hint
        self.retry_after = retry_after


def valid_model(model):
    return isinstance(model, str) and MODEL_PATTERN.fullmatch(model) is not None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def provider_request(key, model, prompt, images=(), structured=False):
    """One HTTP attempt only; authentication is a header, never a URL or log."""
    parts = [{'text': prompt}]
    parts += [{'inline_data': {'mime_type': 'image/jpeg', 'data': base64.b64encode(image).decode('ascii')}} for image in images]
    payload = {'contents': [{'role': 'user', 'parts': parts}]}
    if structured:
        payload['generationConfig'] = {'responseMimeType': 'application/json'}
    req = urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/' + model + ':generateContent',
        data=json.dumps(payload).encode(), headers={'x-goog-api-key': key, 'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=120) as response:
            raw = json.loads(response.read(4_000_001))
    except urllib.error.HTTPError as error:
        code = error.code
        retry = error.headers.get('Retry-After', '') if error.headers else ''
        try: seconds = min(86400, max(0, int(retry)))
        except (ValueError, TypeError): seconds = 0
        # Only inspect structured RetryInfo, never log or return raw provider errors.
        try:
            body = json.loads(error.read(65536))
            for detail in body.get('error', {}).get('details', []):
                value = str(detail.get('retryDelay', ''))
                if re.fullmatch(r'\d+(?:\.\d+)?s', value): seconds = max(seconds, min(86400, int(float(value[:-1])) + 1))
        except Exception: pass
        finally: error.close()
        hint = {429:'Gemini quota or rate limit (429). Check AI Studio usage.', 400:'Gemini rejected the request (400).', 401:'Gemini authentication failed (401).', 403:'Gemini permission denied (403).', 404:'Gemini model not found (404).', 503:'Gemini temporarily unavailable (503).'} .get(code, f'Gemini HTTP error ({code}).')
        raise AIError(code, hint, seconds) from None
    except (TimeoutError, urllib.error.URLError, OSError):
        raise AIError('network', 'Gemini connection failed or timed out.') from None
    except (ValueError, TypeError):
        raise AIError('invalid', 'Gemini returned invalid data.') from None
    try:
        content = raw['candidates'][0]['content']['parts']
        result = '\n'.join(p['text'] for p in content if isinstance(p.get('text'), str) and not p.get('thought')).strip()
        if not result: raise ValueError()
        return result
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise AIError('invalid', 'Gemini returned no usable text.') from None


class AIManager:
    def __init__(self, path, key, default_model, transport=None):
        self.path = path
        self.key = key
        self.default_model = default_model if valid_model(default_model) else MODELS[0]
        self.transport = transport or provider_request

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path(), timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self):
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS ai_preferences (id INTEGER PRIMARY KEY CHECK(id=1), model TEXT NOT NULL, mode TEXT NOT NULL, fallback TEXT NOT NULL, cache INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_requests (id INTEGER PRIMARY KEY, created REAL NOT NULL, model TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL, duration REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_cooldowns (model TEXT PRIMARY KEY, until_time REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS ai_photo_cache (cache_key TEXT PRIMARY KEY, created REAL NOT NULL, result TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS ai_requests_model_time ON ai_requests(model,created);''')
            db.execute('DELETE FROM ai_photo_cache WHERE created < ?', (time.time()-CACHE_TTL,))
            db.execute('DELETE FROM ai_requests WHERE created < ?', (time.time()-30*86400,))

    def settings(self):
        with self.db() as db:
            row = db.execute('SELECT model,mode,fallback,cache FROM ai_preferences WHERE id=1').fetchone()
        return dict(row) if row else dict(model=self.default_model, mode='economy', fallback='', cache=0)

    def save(self, model, mode, fallback, cache):
        if not valid_model(model) or (fallback and (not valid_model(fallback) or fallback == model)) or mode not in ('economy','advanced'):
            raise ValueError('Choose valid, different model names and an estimating mode.')
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO ai_preferences VALUES (1,?,?,?,?)', (model,mode,fallback,int(bool(cache))))
            if not cache: db.execute('DELETE FROM ai_photo_cache')

    def clear_cache(self):
        with self.db() as db: db.execute('DELETE FROM ai_photo_cache')

    def cache_key(self, settings, prompt, images):
        h=hashlib.sha256(json.dumps(['phase47-photo-v1',settings['model'],settings['fallback'],prompt]).encode())
        for image in images: h.update(hashlib.sha256(image).digest())
        return h.hexdigest()

    def get_cache(self, key):
        with self.db() as db:
            db.execute('DELETE FROM ai_photo_cache WHERE created < ?', (time.time()-CACHE_TTL,))
            row=db.execute('SELECT result FROM ai_photo_cache WHERE cache_key=?',(key,)).fetchone()
        return json.loads(row['result']) if row else None

    def put_cache(self, key, analysis):
        with self.db() as db:
            # A disabled preference or cache clear must not enable persistence by itself.
            pref=db.execute('SELECT cache FROM ai_preferences WHERE id=1').fetchone()
            if not pref or not pref['cache']: return
            db.execute('INSERT OR REPLACE INTO ai_photo_cache VALUES (?,?,?)',(key,time.time(),json.dumps(analysis)))
            db.execute('DELETE FROM ai_photo_cache WHERE cache_key IN (SELECT cache_key FROM ai_photo_cache ORDER BY created DESC LIMIT -1 OFFSET ?)',(MAX_CACHE,))

    def log(self, model, action, outcome, start=None):
        now=time.time()
        with self.db() as db:
            db.execute('INSERT INTO ai_requests(created,model,action,outcome,duration) VALUES (?,?,?,?,?)',(start if start is not None else now,model,action,outcome,round(now-start,2) if start is not None else 0))
            db.execute('DELETE FROM ai_requests WHERE created < ?', (now-30*86400,))

    def dashboard(self):
        now=time.time()
        with self.db() as db:
            db.execute('DELETE FROM ai_photo_cache WHERE created < ?', (now-CACHE_TTL,))
            stats=dict(db.execute("SELECT COUNT(CASE WHEN outcome!='cache hit' THEN 1 END) AS attempts, COUNT(CASE WHEN outcome='success' THEN 1 END) AS success, COUNT(CASE WHEN outcome NOT IN ('success','cache hit') THEN 1 END) AS failures, COUNT(CASE WHEN outcome='cache hit' THEN 1 END) AS hits FROM ai_requests WHERE created >= ?",(now-86400,)).fetchone())
            rows=[dict(r) for r in db.execute('SELECT * FROM ai_requests ORDER BY id DESC LIMIT 30')]
            cooldowns=[dict(r) for r in db.execute('SELECT * FROM ai_cooldowns WHERE until_time>? ORDER BY until_time DESC',(now,))]
            cached=db.execute('SELECT COUNT(*) FROM ai_photo_cache').fetchone()[0]
        for row in rows: row['when']=datetime.fromtimestamp(row['created']).strftime('%b %d %H:%M:%S')
        for row in cooldowns: row['seconds']=max(1,int(row['until_time']-now)+1)
        return stats,rows,cooldowns,cached

    def _check_limit(self, model):
        now=time.time()
        with self.db() as db:
            row=db.execute('SELECT until_time FROM ai_cooldowns WHERE model=?',(model,)).fetchone()
            count=db.execute("SELECT COUNT(*) FROM ai_requests WHERE model=? AND created>? AND outcome!='cache hit'",(model,now-60)).fetchone()[0]
        if row and row['until_time']>now:
            raise AIError(429, f'Local cooldown for {model}: retry in {int(row["until_time"]-now)+1} seconds. Check AI Studio if daily quota is exhausted.')
        if count>=4:
            raise AIError(429, f'Local request guard for {model}: four API attempts in one minute. Retry after the minute passes.')

    def generate(self, prompt, images=(), structured=False, action='generation', settings=None, allow_fallback=True):
        if not self.key(): raise AIError(401,'Gemini API key missing. Set GEMINI_API_KEY outside the source code.')
        config=settings or self.settings()
        models=[config['model']]
        if allow_fallback and config['fallback'] and config['fallback'] != models[0]: models.append(config['fallback'])
        if not LOCK.acquire(blocking=False): raise AIError('busy','Another AI request is in progress. Finish it before trying again.')
        try:
            last=None
            for model in models:
                try:
                    self._check_limit(model)
                except AIError as err:
                    last=err; continue
                start=time.time()
                try:
                    result=self.transport(self.key(), model, prompt, images, structured)
                    if not isinstance(result,str) or not result.strip(): raise AIError('invalid','Gemini returned no usable text.')
                    if structured:
                        # Validate JSON before logging success; domain validation remains in app.
                        try:
                            parsed=json.loads(result)
                            if not isinstance(parsed,dict): raise ValueError()
                        except (ValueError,TypeError): raise AIError('invalid','Gemini returned invalid JSON.') from None
                    self.log(model,action,'success',start)
                    return result,model
                except AIError as err:
                    last=err
                    self.log(model,action,str(err.code),start)
                    if err.code in (429,500,502,503,504,'network'):
                        seconds=max(60 if err.code==429 else 30,err.retry_after)
                        with self.db() as db: db.execute('INSERT OR REPLACE INTO ai_cooldowns VALUES (?,?)',(model,time.time()+seconds))
                    if err.code not in (429,404,500,502,503,504,'network'): raise
                except Exception:
                    self.log(model,action,'internal error',start)
                    raise AIError('internal','AI request could not be processed.') from None
            raise last or AIError('internal','AI request could not be processed.')
        finally: LOCK.release()
