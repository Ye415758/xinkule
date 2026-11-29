import sys, json, pathlib
sys.path.insert(0,'claude')
from lab import vclock
from head_to_head import *
from evaluate import resolve
from concurrent.futures import ProcessPoolExecutor
ticks = json.loads(open('claude/lab/clock.json', encoding='utf-8-sig').read())
CASES=[('hunter',1823015290,'native'),('smallloop',1218349879,'native'),('smallloop',1495821963,'native'),('hunter',1768974130,'native'),('pressure-rival',1014335866,'native')]
def run(args):
    cand, opp, seed, prof, seat = args
    stem=pathlib.Path(cand).stem
    t=dict(ticks); t['_candidates']=[stem]
    vclock.install_ticks(t)
    board = practice_map(seed, prof)
    game = Game(board, max_turns=600)
    cp=str(pathlib.Path(cand).resolve())
    op = resolve(opp) if opp!='smallloop' else str(pathlib.Path('claude/lab/archetypes/smallloop.py').resolve())
    specs=[('c','python',cp),(opp,'python',op)]
    if seat==1: specs=specs[::-1]
    bots=[make_bot(specs[i], board,i,600,5.0,ExitStack()) for i in (0,1)]
    downs=[0,0]
    for t in range(600):
        sc=tuple(game.score(i) for i in (0,1))
        cm=[b.act(game,sc)[0] for b in bots]
        game.step(cm)
    return (stem,opp,seed,seat,[game.score(0),game.score(1)])
if __name__=='__main__':
    jobs=[(c,o,s,p,seat) for c in ('claude/strategy.py','claude/versions/v18.py') for (o,s,p) in CASES for seat in (0,1)]
    with ProcessPoolExecutor(10) as ex:
        for r in ex.map(run,jobs): 
            me = r[4][r[3]]; en=r[4][1-r[3]]
            print(r[0],r[1],r[2],'seat',r[3],'me',me,'opp',en)
