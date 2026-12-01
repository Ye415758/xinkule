#include "s60_threat.hpp"
#include <cassert>
#include <chrono>
int main() {
 using namespace s60;
 Board b; b.n=9; b.max_turns=30; b.steps.fill(1); b.tile.fill('.');
 b.spawn={3*b.n+1,3*b.n+7}; b.prepare();
 State s; s.beam[0]={3*b.n+1,1,0,true}; s.beam[1]={3*b.n+7,3,0,true};
 for(int y=2;y<=4;++y) for(int x=0;x<=2;++x) s.land[0].put(y*b.n+x,b.n);
 for(int y=2;y<=4;++y) for(int x=6;x<=8;++x) s.land[1].put(y*b.n+x,b.n);
 ThreatAnalyzer a; std::array<bool,4> allowed{true,true,true,true};
 auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(2);
 auto normal=a.analyze(b,s,0,3,allowed,deadline,20000);
 assert(normal.complete);
 assert(normal.map.reach[0].by_ply[1].has(3*b.n+2,b.n));
 assert(!normal.map.reach[0].by_ply[2].has(3*b.n+3,b.n));
 b.steps[3*b.n+1]=2; b.prepare();
 auto windy=a.analyze(b,s,0,3,allowed,deadline,20000);
 assert(windy.complete);
 assert(windy.map.reach[0].by_ply[2].has(3*b.n+3,b.n));
 s.trail[0].put(3*b.n+2,b.n);
 auto selfcut=a.analyze(b,s,0,3,allowed,deadline,20000);
 assert(selfcut.complete);
 assert(!selfcut.map.reach[0].by_ply[2].has(3*b.n+3,b.n));
 s.trail[0]={};
 auto limited=a.analyze(b,s,0,3,allowed,std::chrono::steady_clock::now()+std::chrono::seconds(2),1);
 assert(!limited.complete || !limited.forced_attack);
 return 0;
}