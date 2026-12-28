"""Single-attempt SSE receipts. Preserve partial bytes and reported usage on failure."""
import io
import time
from datetime import datetime,timezone
from urllib.error import HTTPError

from . import RUN,ac,save,require
from .protocol import MODEL, PROMPT, N, a, b
from .screen import bind

ledger=a.ledger
ll=ledger.ll


def legal(answer):
    if not isinstance(answer,dict) or not isinstance(answer.get('recipes'),list):
        return []
    return [r for r in answer['recipes'] if isinstance(r,list) and 0<len(r)<=7 and
            all(isinstance(k,str) and k in a.ACTIONS for k in r)]


def payload(o,seed):
    packet=o.packet()
    packet.update(allowed=list(a.ACTIONS),seed=seed,examples=o.recall.get('recipes',[]),
        rules=o.recall.get('rules',[]),avoid=list(o.recall.get('anti',{})),
        wide=[r['metrics']['wide'] for r in o.rows],
        allowed_semantics='root/mid/outer/tie/leg depths mm, web thickness mm, seat kN/mm, extend/raise mm, sway bay count, bottom brace coverage, deck and grade substitution')
    return ledger.request(PROMPT,[ac.encode(packet).decode()])


def issue(name,request):
    folder=RUN/'sse'/name
    require(folder.resolve()==folder and request['model']==MODEL and request['stream'],'request')
    if folder.exists():
        return
    folder.mkdir(parents=True)
    start=time.monotonic()
    utc=datetime.now(timezone.utc).isoformat()
    def transport(body,timeout,token):
        req=ll.Request(ll.BASE+'/chat/completions',body,{'Content-Type':'application/json',
            'Accept':'text/event-stream','Authorization':'Bearer '+token},method='POST')
        data=bytearray()
        try:
            with ll.build_opener(ll._NoRedirect()).open(req,timeout=timeout) as response:
                for line in response:
                    data.extend(line)
        except HTTPError as exc:
            raw=exc.read()
            ll.check_public(raw,token)
            save(folder/'http_error.txt',raw)
            raise
        finally:
            if data:
                ll.check_public(bytes(data),token)
                save(folder/'stream.sse',bytes(data))
        return ll.parse_sse(io.BytesIO(data))
    try:
        ll.transmit(request,name,folder/'record.json',transport=transport,retries=0)
    except ll.LiveError as exc:
        err=dict(error=str(exc),request=request,call_id=name,utc=utc,engineering_release=False,
                 latency_ms=round(1000*(time.monotonic()-start),3))
        save(folder/'error.json',dict(err,seal=ll.digest(err)))
    for p in folder.iterdir():
        p.chmod(0o444)


def replay(name,request):
    folder=RUN/'sse'/name
    require(folder.resolve()==folder and request['model']==MODEL==ll.MODEL and request['stream'] is True,
            'provider')
    for p in folder.iterdir():
        ll.check_public(p.read_bytes())
    answer,row=bind(ledger.call,RUN=RUN/'sse')(name,request,False)
    require(row['call_id']==name and row['latency_ms']>0 and row['engineering_release'] is False and
            (folder/'record.json').exists()!=(folder/'error.json').exists(),'receipt')
    usage=row.get('usage')
    wire=folder/'stream.sse'
    status='accepted'
    if 'error' in row:
        status='error'
        if wire.exists():
            for line in wire.read_bytes().splitlines():
                if line.startswith(b'data:') and line[5:].strip() not in (b'',b'[DONE]'):
                    try:
                        obj=ll.strict_loads(line[5:].decode())
                    except ValueError:
                        continue
                    if isinstance(obj,dict):
                        usage=obj.get('usage') or usage
    elif not usage or row['finish_reason']!='stop' or not legal(answer):
        status='unusable'
    counts={k:usage[k] if usage else None for k in ('prompt_tokens','completion_tokens','total_tokens')}
    if usage:
        require(counts['total_tokens']==counts['prompt_tokens']+counts['completion_tokens']>0,'token count')
    return legal(answer),dict(id=name,status=status,seal=row['seal'],latency_ms=row['latency_ms'],
        error=row.get('error'),files={p.name:ac.sha(p) for p in folder.iterdir()},**counts)


def guided(o,arm,seed,rng):
    o.probe(7,2)
    require(len(o.interactions)==2,'missing cells')
    request=payload(o,seed)
    history=[]
    for i in range(12):
        name=f'A{arm}_{o.base.name}_{seed}_{i:02}'
        if i>=2 and not (RUN/'sse'/name).exists():
            time.sleep(min(30,2**(i-1)))
        issue(name,request)
        recipes,r=replay(name,request)
        history.append(r)
        if r['status']=='accepted':
            break
    else:
        raise ValueError('live stream attempts exhausted')
    o.counts['tokens']=sum(r['total_tokens'] or 0 for r in history)
    used=[]
    for recipe in recipes:
        if len(o.rows)==N:
            break
        before=len(o.rows)
        o.propose(recipe)
        if len(o.rows)>before:
            used.append(before)
    while len(o.rows)<N:
        leaders=sorted(o.rows,key=b.ranking(o.rows))[:6]
        x,y=rng.sample(leaders,2)
        o.propose(b.mutate(x['recipe'],y['recipe'],rng))
    return dict(used=used,attempts=history,request_sha256=ll.digest(request))

