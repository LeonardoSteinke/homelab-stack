#!/usr/bin/env python3
"""Liga os serviços entre si depois que os containers sobem.

Só acrescenta o que falta: rodar de novo não desfaz ajustes feitos pelo site.
Uso: python3 instalador/provisionar.py   (chamado pelo setup.sh)
"""
import http.cookiejar, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PORTAS = {'radarr': 7878, 'sonarr': 8989, 'prowlarr': 9696}
ESPERA = int(os.environ.get('ESPERA', '180'))


def diz(t): print(f'  {t}', flush=True)


def ambiente(arquivo=RAIZ / '.env'):
    """Lê o .env sem executá-lo."""
    d = {}
    for l in arquivo.read_text(encoding='utf-8').splitlines():
        k, s, v = l.partition('=')
        if s and not l.lstrip().startswith('#'): d[k.strip()] = v[1:-1] if len(v) > 1 and v[0] == v[-1] == "'" else v
    return d


def espera(nome, teste):
    fim = time.time() + ESPERA
    while time.time() < fim:
        try:
            r = teste()
            if r: return r
        except (OSError, ValueError, AttributeError, ET.ParseError): pass
        time.sleep(2)
    raise RuntimeError(f'{nome} não respondeu em {ESPERA} s')


class Arr:
    def __init__(self, app, versao='v3'):
        self.app = app
        self.chave = espera(app, lambda: ET.parse(RAIZ / f'config/{app}/config.xml').getroot().find('ApiKey').text)
        self.base = f'http://127.0.0.1:{PORTAS[app]}/api/{versao}/'
        espera(app, lambda: self('system/status'))

    def __call__(self, rota, corpo=None, metodo=None):
        rq = urllib.request.Request(self.base + rota, None if corpo is None else json.dumps(corpo).encode(), method=metodo or ('GET' if corpo is None else 'POST'),
                                    headers={'X-Api-Key': self.chave, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(rq, timeout=90) as r: b = r.read()
        except urllib.error.HTTPError as e: raise RuntimeError(f'{self.app}: {rota} devolveu {e.code}: {e.read(300).decode(errors="replace")}') from None
        return json.loads(b) if b else None

    def modelo(self, rota, implementacao, nome, **campos):
        """Monta um cadastro a partir do modelo que o próprio serviço oferece."""
        m = next(x for x in self(rota + '/schema') if x['implementation'] == implementacao)
        for f in m['fields']:
            if f['name'] in campos: f['value'] = campos[f['name']]
        m.pop('presets', None); m.update(name=nome, enable=True)
        return m


def qualidade(a, pasta):
    if not any(r['path'] == pasta for r in a('rootfolder')):
        a('rootfolder', {'path': pasta}); diz(f'{a.app}: pasta {pasta}')
    formatos = json.loads((RAIZ / 'instalador/formatos.json').read_text(encoding='utf-8'))[a.app]
    tem = {c['name'] for c in a('customformat')}
    for f in formatos:
        if f['name'] not in tem: a('customformat', {k: v for k, v in f.items() if k != 'nota'})
    notas = {f['name']: f['nota'] for f in formatos}; mudou = 0
    for p in a('qualityprofile'):                   # só perfis em que ninguém deu nota ainda
        if any(f['score'] for f in p['formatItems']): continue
        for f in p['formatItems']: f['score'] = notas.get(f['name'], 0)
        p['minFormatScore'] = 0; a(f'qualityprofile/{p["id"]}', p, 'PUT'); mudou += 1
    if not mudou: return
    for d in a('qualitydefinition'):
        if re.search(r'720p|1080p', d['title']) and (d.get('maxSize') or 999) > 70:
            a(f'qualitydefinition/{d["id"]}', {**d, 'preferredSize': 50, 'maxSize': 70}, 'PUT')
    diz(f'{a.app}: {len(formatos)} regras de áudio e origem em {mudou} perfis; até 70 MB por minuto em 720p e 1080p')


def qbittorrent(env):
    """Troca a senha provisória do primeiro início pela do .env."""
    base = 'http://127.0.0.1:8080/api/v2/'
    ab = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def chama(rota, **dados):
        with ab.open(urllib.request.Request(base + rota, urllib.parse.urlencode(dados).encode(), {'Referer': 'http://127.0.0.1:8080'}), timeout=20) as r: return r.status, r.read().decode()

    def entra(u, s):
        try: st, corpo = chama('auth/login', username=u, password=s)
        except urllib.error.HTTPError: return False
        return st in (200, 204) and 'Fails' not in corpo

    def vivo():
        try: urllib.request.urlopen('http://127.0.0.1:8080/', timeout=5).close()
        except urllib.error.HTTPError: pass
        return True
    espera('qbittorrent', vivo)
    u, s = env['QBITTORRENT_USER'], env['QBITTORRENT_PASSWORD']
    if entra(u, s): return
    def provisoria():
        r = subprocess.run(['docker', 'logs', 'qbittorrent'], capture_output=True, text=True)
        m = re.findall(r'temporary password.*?:\s*(\S+)', r.stdout + r.stderr); return m and m[-1]
    try: t = espera('senha provisória do qbittorrent', provisoria)
    except RuntimeError: t = ''
    if not t or not entra('admin', t):
        raise RuntimeError('qbittorrent: já tem outra senha; ponha a senha certa em QBITTORRENT_PASSWORD no .env e rode de novo')
    chama('app/setPreferences', json=json.dumps({'web_ui_username': u, 'web_ui_password': s, 'web_ui_domain_list': '*', 'save_path': '/downloads'}))
    diz('qbittorrent: usuário e senha definidos')


def baixador(a, env):
    if any(d['implementation'] == 'QBittorrent' for d in a('downloadclient')): return
    a('downloadclient', a.modelo('downloadclient', 'QBittorrent', 'qBittorrent', host='qbittorrent', port=8080, username=env['QBITTORRENT_USER'], password=env['QBITTORRENT_PASSWORD']))
    diz(f'{a.app}: ligado ao qbittorrent')


def prowlarr(arrs, perfis):
    p = Arr('prowlarr', 'v1'); tem = {x['implementation'].lower() for x in p('applications')}
    for a in arrs:
        if a.app in tem: continue
        m = p.modelo('applications', a.app.capitalize(), a.app.capitalize(), prowlarrUrl='http://prowlarr:9696', baseUrl=f'http://{a.app}:{PORTAS[a.app]}', apiKey=a.chave)
        m['syncLevel'] = 'fullSync'; p('applications', m); diz(f'prowlarr: ligado ao {a.app}')
    if 'flaresolverr' in perfis and not p('indexerProxy'):
        t = next((x for x in p('tag') if x['label'] == 'flaresolverr'), None) or p('tag', {'label': 'flaresolverr'})
        m = p.modelo('indexerProxy', 'FlareSolverr', 'FlareSolverr', host='http://flaresolverr:8191/'); m['tags'] = [t['id']]
        p('indexerProxy', m); diz('prowlarr: FlareSolverr pronto (use a etiqueta "flaresolverr" no indexador que precisar)')


def bazarr(arrs, env):
    cfg = RAIZ / 'config/bazarr/config/config.yaml'
    chave = espera('bazarr', lambda: re.search(r'^auth:\n(?:  .*\n)*?  apikey: [\'"]?(\w+)', cfg.read_text(), re.M)[1] if cfg.exists() else None)

    def chama(rota, dados=None):
        rq = urllib.request.Request('http://127.0.0.1:6767/api/' + rota, urllib.parse.urlencode(dados, doseq=True).encode() if dados else None, {'X-API-KEY': chave})
        with urllib.request.urlopen(rq, timeout=90) as r: b = r.read()
        return json.loads(b) if b else None
    espera('bazarr', lambda: chama('system/status'))
    atual = chama('system/settings'); d = {}
    for a in arrs:
        if not atual['general'].get('use_' + a.app):
            d.update({f'settings-general-use_{a.app}': 'true', f'settings-{a.app}-ip': a.app, f'settings-{a.app}-port': PORTAS[a.app], f'settings-{a.app}-apikey': a.chave})
    if not chama('system/languages/profiles'):
        item = {'id': 1, 'language': 'pb', 'audio_exclude': 'False', 'audio_only_include': 'False', 'hi': 'False', 'forced': 'False'}
        d['languages-enabled'] = ['pb', 'en']
        d['languages-profiles'] = json.dumps([{'profileId': 1, 'name': 'Português BR', 'cutoff': None, 'items': [item], 'mustContain': [], 'mustNotContain': [], 'originalFormat': None, 'tag': None}])
        d.update({'settings-general-serie_default_enabled': 'true', 'settings-general-serie_default_profile': 1, 'settings-general-movie_default_enabled': 'true', 'settings-general-movie_default_profile': 1,
                  'settings-general-use_embedded_subs': 'true', 'settings-subsync-use_subsync': 'true'})
    if env.get('OPENSUBTITLES_USER') and not atual['general'].get('enabled_providers'):
        d.update({'settings-general-enabled_providers': ['opensubtitlescom'], 'settings-opensubtitlescom-username': env['OPENSUBTITLES_USER'], 'settings-opensubtitlescom-password': env.get('OPENSUBTITLES_PASS', '')})
    if d: chama('system/settings', d); diz('bazarr: legendas em português ligadas ao radarr e ao sonarr')


def docker(*a, entrada=None):
    r = subprocess.run(['docker', *a], input=entrada, capture_output=True, text=True, timeout=120)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
    return r.stdout.strip()


def responde(url):
    def f():
        with urllib.request.urlopen(url, timeout=5) as r: return r.status == 200
    return f


def immich():
    """Ajustes para máquina simples; só entram se ninguém configurou nada ainda."""
    espera('immich', responde('http://127.0.0.1:2283/api/server/ping'))
    cfg = {'job': {k: {'concurrency': 1} for k in ('smartSearch', 'faceDetection', 'thumbnailGeneration')},
           'machineLearning': {'ocr': {'enabled': False}}, 'storageTemplate': {'enabled': True, 'template': '{{y}}/{{MM}}/{{filename}}'}}
    r = docker('exec', '-i', 'immich_postgres', 'sh', '-c', 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
               entrada=f"insert into system_metadata (key, value) values ('system-config', '{json.dumps(cfg)}') on conflict do nothing;")
    if r.endswith('1'):
        docker('restart', 'immich_server'); espera('immich', responde('http://127.0.0.1:2283/api/server/ping'))
        diz('immich: pastas por ano e mês, uma tarefa pesada por vez')


def calibre():
    """Troca a senha de fábrica (admin/admin123) pela de projects/calibre/.env."""
    espera('calibre', responde('http://127.0.0.1:8083/login'))
    senha = ambiente(RAIZ / 'projects/calibre/.env')['CWA_ADMIN_PASSWORD']
    fabrica = "import sqlite3,sys;from werkzeug.security import check_password_hash as c;h=sqlite3.connect('/config/app.db').execute(\"select password from user where name='admin'\").fetchone();sys.exit(0 if h and c(h[0],'admin123') else 3)"
    r = subprocess.run(['docker', 'exec', 'calibre_web', 'python3', '-c', fabrica], capture_output=True, text=True)
    if r.returncode == 3: return
    if r.returncode: raise RuntimeError(r.stderr.strip()[-300:])
    docker('exec', 'calibre_web', 'python3', '/app/calibre-web-automated/cps.py', '-p', '/config/app.db', '-s', f'admin:{senha}')
    docker('exec', 'calibre_web', 'python3', '-c', "import sqlite3;c=sqlite3.connect('/config/app.db');c.execute(\"update user set locale='pt_BR' where name='admin'\");c.commit()")
    docker('restart', 'calibre_web'); espera('calibre', responde('http://127.0.0.1:8083/login')); diz('calibre: senha trocada e site em português')


def main():
    env = ambiente(); perfis = env.get('COMPOSE_PROFILES', '').split(','); escolhas = env.get('SERVICOS', '').split(','); falhas = []

    def tenta(nome, f, *a):
        try: return f(*a)
        except Exception as e: falhas.append(nome); print(f'  ! {nome}: {e}', file=sys.stderr)
    if 'filmes' in escolhas:
        tenta('qbittorrent', qbittorrent, env)
        arrs = []
        for app, pasta in (('radarr', '/movies'), ('sonarr', '/tv')):
            a = tenta(app, Arr, app)
            if a: arrs.append(a); tenta(app + ' (qualidade)', qualidade, a, pasta); tenta(app + ' (download)', baixador, a, env)
        tenta('prowlarr', prowlarr, arrs, perfis); tenta('bazarr', bazarr, arrs, env)
    if 'fotos' in escolhas: tenta('immich', immich)
    if 'livros' in escolhas: tenta('calibre', calibre)
    if falhas: sys.exit('  Ficou faltando: ' + ', '.join(falhas) + '. Rode de novo: python3 instalador/provisionar.py')
    diz('tudo ligado')


if __name__ == '__main__': main()
