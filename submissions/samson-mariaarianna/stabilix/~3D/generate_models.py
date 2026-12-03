"""Landmark-specific conceptual centerline models. Run: python generate_models.py.
Dependencies: numpy matplotlib networkx ezdxf. Units: metres.
Geometry and topology only; no structural analysis or as-built certification.
"""
from pathlib import Path
import csv, json, math, zipfile
import numpy as np
import networkx as nx
import ezdxf
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from mpl_toolkits.mplot3d.art3d import Line3DCollection

ROOT=Path(__file__).resolve().parent
MODELS=[]
class Model:
    def __init__(self,name,change,refs,confirmed,assumptions):
        self.name=name; self.slug=name.lower().replace(' ','_'); self.change=change
        self.refs=refs; self.confirmed=confirmed; self.assumptions=assumptions
        self.nodes=[]; self.members=[]; self.keys={}; self.edges=set(); self.supports=[]; self.context=[]
        MODELS.append(self)
    def n(self,p):
        p=tuple(round(float(v),6) for v in p)
        if p not in self.keys:
            self.keys[p]=len(self.nodes)+1; self.nodes.append(p)
        return self.keys[p]
    def line(self,p,q,g):
        a=self.n(p); b=self.n(q)
        if a==b:return
        key=tuple(sorted((a,b)))
        if key not in self.edges:
            self.edges.add(key); self.members.append((a,b,g))
    def poly(self,pts,g,closed=False):
        for a,b in zip(pts,pts[1:]):self.line(a,b,g)
        if closed:self.line(pts[-1],pts[0],g)
    def support(self,p):
        i=self.n(p)
        if i not in self.supports:self.supports.append(i)
    def visual(self,pts):
        self.context.extend(zip(pts,pts[1:]))

def grid(a,b,step): return list(np.linspace(a,b,max(1,round((b-a)/step))+1))
def ring(cx,cy,z,w,d=None):
    d=w if d is None else d
    return [(cx-w/2,cy-d/2,z),(cx+w/2,cy-d/2,z),(cx+w/2,cy+d/2,z),(cx-w/2,cy+d/2,z)]
def box(m,cx,cy,z0,z1,w,d,visual=False):
    r=ring(cx,cy,z0,w,d); s=ring(cx,cy,z1,w,d)
    if visual:
        m.visual(r+[r[0]]);m.visual(s+[s[0]])
        for a,b in zip(r,s):m.visual([a,b])
    else:
        m.poly(r,'PIER_OUTLINE',True);m.poly(s,'PIER_OUTLINE',True)
        for a,b in zip(r,s):m.line(a,b,'PIER_OUTLINE')

def deck(m,xs,ys,z,depth=3):
    for y in ys:
        m.poly([(x,y,z) for x in xs],'DECK_CHORD')
    for x in xs:m.poly([(x,y,z) for y in ys],'FLOOR_BEAM')
    for y in (ys[0],ys[-1]):
        m.poly([(x,y,z-depth) for x in xs],'DECK_CHORD')
        for i,x in enumerate(xs):
            m.line((x,y,z),(x,y,z-depth),'DECK_WEB')
            if i<len(xs)-1:m.line((x,y,z-depth),(xs[i+1],y,z),'DECK_WEB')
    for i in range(len(xs)-1):
        m.line((xs[i],ys[0],z),(xs[i+1],ys[-1],z),'DECK_PLAN_BRACE')

def arch_bridge(name,L,W,deckz,lowend,lowcrown,upend,upcrown,panels,change,refs,confirmed):
    m=Model(name,change,refs,confirmed,'Parabolic chord interpolation, rib spacing, deck datum, web arrangement and all minor geometry are approximations. Architectural pylons are visual-only outlines.')
    xs=grid(0,L,L/panels);ys=[-W/2,-W*.38,0,W*.38,W/2]
    deck(m,xs,ys,deckz,4)
    curves=[]
    for y in [-W*.38,W*.38]:
        lower=[];upper=[]
        for x in xs:
            f=4*x/L*(1-x/L)
            lower.append((x,y,lowend+(lowcrown-lowend)*f))
            upper.append((x,y,upend+(upcrown-upend)*f))
        curves.append((lower,upper));m.poly(lower,'ARCH_CHORD');m.poly(upper,'ARCH_CHORD')
        for i,x in enumerate(xs):
            m.line(lower[i],upper[i],'ARCH_WEB')
            m.line(lower[i],(x,y,deckz),'HANGER' if lower[i][2]>deckz else 'SPANDREL_POST')
            if i<len(xs)-1:
                a,b=(lower[i],upper[i+1]) if i%2==0 else (upper[i],lower[i+1])
                m.line(a,b,'ARCH_DIAGONAL')
        m.support(lower[0]);m.support(lower[-1])
    for i in range(len(xs)):
        for j in [0,1]:
            m.line(curves[0][j][i],curves[1][j][i],'ARCH_TRANSVERSE')
            if i<len(xs)-1:m.line(curves[0][j][i],curves[1][j][i+1],'ARCH_LATERAL')
    if name!='Bayonne Bridge':
        for x in [0,L]:
            for y in [-W*.57,W*.57]:box(m,x,y,0,89 if name.startswith('Sydney') else 70,17 if L>400 else 12,13,True)
    return m

def suspension(name,L,side,W,top,deckz,depth,sag,change,refs,confirmed,brooklyn=False):
    m=Model(name,change,refs,confirmed,'Cable profiles are parabolas, not solved catenaries. Deck elevation, sag, tower panel spacing, side anchorage geometry and minor dimensions are approximate. Masonry outlines are visual abstractions.')
    xs=sorted(set(grid(-side,0,18)+grid(0,L,18)+grid(L,L+side,18)))
    ys=[-W/2,-W/6,W/6,W/2] if brooklyn else [-W/2,0,W/2]
    deck(m,xs,ys,deckz,depth)
    cableys=ys if brooklyn else [-W/2,W/2]
    for y in cableys:
        cable=[]
        for x in xs:
            if x<0:
                t=(x+side)/side; z=deckz+8+(top-deckz-8)*t-20*t*(1-t)
            elif x>L:
                t=(L+side-x)/side; z=deckz+8+(top-deckz-8)*t-20*t*(1-t)
            else:z=top-sag*4*x/L*(1-x/L)
            cable.append((x,y,z))
            if x not in [0,L]:m.line((x,y,deckz),(x,y,z),'HANGER')
        m.poly(cable,'MAIN_CABLE');m.support(cable[0]);m.support(cable[-1])
        for x in [-side,L+side]:m.support((x,y,deckz))
    for x in [0,L]:
        levels=sorted(set([0,deckz]+grid(deckz,top,30)))
        for y in cableys:
            m.poly([(x,y,z) for z in levels],'TOWER_LEG');m.support((x,y,0))
        for z in levels[1:]:m.poly([(x,y,z) for y in cableys],'TOWER_PORTAL')
        if not brooklyn:
            for z0,z1 in zip(levels,levels[1:]):
                if name.startswith('Akashi') or z1<=deckz:
                    m.line((x,-W/2,z0),(x,W/2,z1),'TOWER_DIAGONAL')
                    m.line((x,W/2,z0),(x,-W/2,z1),'TOWER_DIAGONAL')
        else:
            # Recognizable twin pointed masonry openings, kept outside FEM incidence.
            for xx in [x-5,x+5]:
                for a,b in [(-W/2,0),(0,W/2)]:
                    m.visual([(xx,a,deckz),(xx,a,top-20),(xx,(a+b)/2,top-7),(xx,b,top-20),(xx,b,deckz)])
            for y in cableys:
                for direction in [-1,1]:
                    candidates=[v for v in xs if 25<direction*(v-x)<min(L*.27,side*.8)]
                    for v in candidates[::2]:m.line((x,y,top),(v,y,deckz),'DIAGONAL_STAY')
    return m

def cantilever(name,side,main,suspended,W,H,change,refs,confirmed,forth=False):
    m=Model(name,change,refs,confirmed,'Chord shapes, lateral taper, deck datum, panel subdivisions and pier bases are inferred. Cantilever tips and suspended spans are explicit, but actual joint releases and member sections are not assigned.')
    if forth:
        centers=[side,side+main,side+2*main]; end=2*side+2*main
        controls=[(0,8,-6)]
        for k,c in enumerate(centers):
            controls += [(c-36,H-4,-43),(c+36,H-4,-43)]
            if k<2:
                controls += [(c+(main-suspended)/2,10,-6),(c+(main+suspended)/2,10,-6)]
        controls += [(end,8,-6)]
    else:
        centers=[side,side+main];end=2*side+main
        controls=[(0,12,-6),(side,H,-6),(side+(main-suspended)/2,17,-6),(side+(main+suspended)/2,17,-6),(side+main,H,-6),(end,12,-6)]
    controls.sort(); xs=[]
    for a,b in zip(controls,controls[1:]):xs+=grid(a[0],b[0],18)
    xs=sorted(set(xs+centers)); deckz=50 if forth else 35
    deck(m,xs,[-W/2,0,W/2],deckz,3)
    ribs=[]
    for sign in [-1,1]:
        low=[];up=[]
        for x in xs:
            u=np.interp(x,[v[0] for v in controls],[v[1] for v in controls])+deckz
            b=np.interp(x,[v[0] for v in controls],[v[2] for v in controls])+deckz
            # Forth's broad feet and inward leaning upper chords distinguish its towers.
            y=sign*(W/2+(max(0,deckz-b)/43*10 if forth else 0))
            low.append((x,y,b));up.append((x,sign*W/2,u))
        m.poly(low,'LOWER_CHORD');m.poly(up,'UPPER_CHORD');ribs.append((low,up))
        for i,x in enumerate(xs):
            m.line(low[i],(x,sign*W/2,deckz),'DECK_CONNECTION')
            m.line((x,sign*W/2,deckz),up[i],'TRUSS_POST')
            if i<len(xs)-1:
                m.line(low[i] if i%2==0 else up[i],up[i+1] if i%2==0 else low[i+1],'TRUSS_DIAGONAL')
        for c in centers:
            ix=xs.index(c);foot=(c,low[ix][1],0)
            m.line(foot,low[ix],'PIER');m.support(foot)
        m.support(low[0]);m.support(low[-1])
    for i,x in enumerate(xs):
        m.line(ribs[0][1][i],ribs[1][1][i],'TOP_TRANSVERSE')
        m.line(ribs[0][0][i],ribs[1][0][i],'BOTTOM_TRANSVERSE')
        if i<len(xs)-1:m.line(ribs[0][1][i],ribs[1][1][i+1],'TOP_LATERAL')
    return m

def lattice_tower(name,profile,platforms,change,refs,confirmed,eiffel=False):
    m=Model(name,change,refs,confirmed,'Leg and shaft widths between reference levels, decorative arches, platform thicknesses and bracing are visually inferred; no individual riveted member survey. Platform frames represent outlines.')
    zs=[]
    for (a,_),(b,_) in zip(profile,profile[1:]):zs+=grid(a,b,7)
    zs=sorted(set(zs+[p[0] for p in platforms]))
    join=115 if eiffel else 150
    # Four independent lattice legs leave the great openings at the base clear.
    prev=None
    for z in [v for v in zs if v<=join]:
        w=np.interp(z,*zip(*profile)); t=np.interp(z,[0,join],[13 if eiffel else 9,5])
        legs=[ring(sx*(w-t)/2,sy*(w-t)/2,z,t) for sx,sy in [(-1,-1),(1,-1),(1,1),(-1,1)]]
        for k,r in enumerate(legs):
            m.poly(r,'LEG_RING',True)
            if z==0:
                for p in r:m.support(p)
            if prev:
                for j in range(4):
                    m.line(prev[k][j],r[j],'MAIN_LEG')
                    m.line(prev[k][j],r[(j+1)%4],'LEG_LATTICE')
                    m.line(prev[k][(j+1)%4],r[j],'LEG_LATTICE')
        prev=legs
        if any(abs(z-p[0])<1e-5 for p in platforms) or z==join:
            centers=[tuple(np.mean(r,axis=0)) for r in legs]
            m.poly(centers,'PLATFORM',True)
            for r,c in zip(legs,centers):
                for p in r:m.line(c,p,'PLATFORM')
    w=np.interp(join,*zip(*profile)); upper=ring(0,0,join,w)
    for r,p in zip(prev,upper):
        # Ring ordering agrees with leg ordering.
        m.line(r[0],p,'SHAFT_TRANSITION')
    m.poly(upper,'SHAFT_RING',True)
    for z in [v for v in zs if v>join]:
        w=np.interp(z,*zip(*profile)); new=ring(0,0,z,w)
        m.poly(new,'SHAFT_RING',True)
        for j in range(4):
            m.line(upper[j],new[j],'SHAFT_LEG')
            m.line(upper[j],new[(j+1)%4],'SHAFT_LATTICE')
            m.line(upper[(j+1)%4],new[j],'SHAFT_LATTICE')
        upper=new
    for z,w in platforms:
        r=ring(0,0,z,w); s=ring(0,0,z+4,w)
        m.poly(r,'PLATFORM',True);m.poly(s,'PLATFORM',True)
        for a,b in zip(r,s):m.line(a,b,'PLATFORM')
        # Explicit radial connections to existing geometry at this level.
        candidates=[p for p in m.nodes if abs(p[2]-z)<1e-5 and p not in r]
        for p in r:
            if candidates:m.line(p,min(candidates,key=lambda q:math.dist(p,q)),'PLATFORM')
    if eiffel:
        for axis in [0,1]:
            for sign in [-1,1]:
                pts=[]
                for t in np.linspace(0,math.pi,31):
                    u=46*math.cos(t);z=12+36*math.sin(t)
                    pts.append((u,sign*46,z) if axis==0 else (sign*46,u,z))
                m.visual(pts)
    return m

def millau():
    m=Model('Millau Viaduct','Correct eight-span rhythm, seven centerline pylons, single-plane stays and tall split concrete piers.',
        ['https://www.leviaducdemillau.com/sites/viaducdemillau/accueil-viaduc-de-millau/le-viaduc/les-chiffres-cles.html'],
        {'length_m':2460,'end_spans_m':204,'interior_spans_m':342,'pylons':7,'pylon_height_m':87},
        'Straight level deck approximation (actual alignment is curved and graded). Pier heights [136,245,221,144,136,112,78] m are approximate; splits, stay spacing, deck depth and widths are idealized. Concrete piers are centerline equivalents.')
    centers=[204+342*i for i in range(7)];bounds=[0]+centers+[2460];xs=[]
    for a,b in zip(bounds,bounds[1:]):xs+=grid(a,b,14)
    xs=sorted(set(xs));deck(m,xs,[-16,0,16],0,4.2)
    for c,h in zip(centers,[136,245,221,144,136,112,78]):
        base=(c,0,-h);fork=(c,0,-90 if h>100 else -h*.7)
        m.line(base,fork,'CONCRETE_PIER');m.support(base)
        for dx in [-5,5]:
            p=(c+dx,0,-4.2);m.line(fork,p,'SPLIT_PIER');m.line(p,(c,0,0),'PIER_HEAD')
            m.line((c,0,0),(c+dx,0,20),'PYLON_LEG');m.line((c+dx,0,20),(c,0,38),'PYLON_LEG')
        m.poly([(c,0,z) for z in [38]+list(np.linspace(42,87,11))],'STEEL_PYLON')
        for direction in [-1,1]:
            targets=[x for x in xs if 28<direction*(x-c)<166]
            # Eleven stays in each direction; anchor nodes share deck and pylon incidence.
            targets=sorted(targets,key=lambda x:abs(x-c))
            for j,z in enumerate(np.linspace(42,87,11)):
                x=targets[round(j*(len(targets)-1)/10)]
                m.line((c,0,z),(x,0,0),'CABLE_STAY')
    for x in [0,2460]:m.support((x,0,0))
    return m

def create_models():
    arch_bridge('Sydney Harbour Bridge',503,49,52,16,115.7,73.3,134,28,
        'Retained deep end arch trusses; rebuilt shared deck/hanger joints, added four visual granite pylons and clearer alternating web members.',
        ['https://mhnsw.au/stories/on-this-day/28-jul-1923/'],{'arch_span_m':503,'crown_above_water_m':134})
    arch_bridge('Hell Gate Bridge',297.8,30,43,6,81,57,93,26,
        'Replaced constant-depth arch with deep end panels and shallow crown; added characteristic end-pylon outlines.',
        ['https://ascelibrary.org/doi/10.1061/TACEAT.0002862','https://www.asce.org/about-civil-engineering/history-and-heritage/historic-landmarks/bayonne-bridge/'],{'arch_span_m_approx':297.8})
    arch_bridge('Bayonne Bridge',510.5,29,70,6,91,6,99,40,
        'Tapered arch ribs converge at springings; raised roadway configuration and distinct hanger/spandrel zones.',
        ['https://www.asce.org/about-civil-engineering/history-and-heritage/historic-landmarks/bayonne-bridge/','https://www.panynj.gov/content/dam/corporate/annual-reports/2017.pdf'],{'navigation_clearance_m':65.532,'note':'Clearance is not deck centerline elevation; modeled deck at 70 m is assumed.'})
    suspension('Golden Gate Bridge',1280,343,27,227,75,7.6,142,
        'Added both side spans and anchorages, lowered cable/tower proportions and introduced tiered tower portals.',
        ['https://www.goldengate.org/bridge/history-research/statistics-data/design-construction-stats/'],{'main_span_m':1280,'side_span_m':343,'width_m':27,'tower_above_water_m':227,'tower_above_road_m':152})
    suspension('Akashi Kaikyo Bridge',1991,960,35.5,297,78,14,199,
        'Full three-span suspension system, deep stiffening truss and cross-braced towers.',
        ['https://www.jb-honshi.co.jp/corp_index/company/integrated_report/pdf/2023_booklet_disclosure_00.pdf','https://ocw.u-tokyo.ac.jp/lecture_files/gf_20/11/notes/ja/11koseki.pdf'],{'main_span_m':1991,'side_spans_m':960,'tower_top_m':297})
    suspension('Brooklyn Bridge',486.3,283.46,25.9,84.3,39,5,40,
        'Added side spans, four main cable lines, diagonal stays and paired Gothic arch outlines.',
        ['https://www.nyc.gov/html/dot/html/bridges/brooklyn_bridge.shtml','https://www.nyc.gov/assets/lpc/downloads/pdf/presentation-materials/20180710/Brooklyn%20Bridge.pdf','https://s-media.nyc.gov/agencies/lpc/lp/0098.pdf'],{'main_span_m':486.3,'side_span_m':283.46},True)
    cantilever('Forth Bridge',207.3,521.3,106.7,19,60,
        'Three double-cantilever towers, two suspended center spans, splayed lower chords and side arms replace the generic hump.',
        ['https://www.theforthbridges.org/media/rvrb40ql/forth-bridge-world-heritage-nomination-document.pdf'],{'main_spans_m_rounded':521,'main_span_count':2},True)
    cantilever('Quebec Bridge',219,549,195,29,95,
        'Added anchor arms, tall trusses over the two piers and the low 195 m suspended center span.',
        ['https://www.canada.ca/en/housing-infrastructure-communities/news/2024/05/backgrounder-did-you-know-that-the-quebec-bridge-by-numbers.html'],{'main_span_m':549,'total_length_m':987,'suspended_span_m':195})
    cantilever('Howrah Bridge',99,457.2,171,25,76,
        'Distinct twin cantilever peaks, short anchor arms and a lower suspended central truss.',
        ['https://howrah.gov.in/tourist-place/howrah-bridge/'],{'note':'Government reference supports identification; dimensions 457.2/99/171 m are inherited or approximate, not independently verified here.'})
    millau()
    lattice_tower('Eiffel Tower',[(0,125),(24,99),(57,72),(85,54),(115,40),(170,25),(220,17),(276,10),(300,7),(312,3),(330,.8)],[(57,73),(115,42),(276,14)],
        'Four open splayed lattice legs, first/second-floor platforms, curved silhouette, decorative base arches and antenna transition.',
        ['https://www.toureiffel.paris/fr/le-monument/chiffres-cle','https://www.toureiffel.paris/en/news/history-and-culture/300-330-meters-story-towers-height'],{'height_m':330,'base_width_m':125,'first_floor_m':57,'second_floor_m':115},True)
    lattice_tower('Tokyo Tower',[(0,80),(30,67),(60,53),(100,38),(140,26),(150,24),(180,18),(210,13),(250,8),(270,6),(300,3),(333,1)],[(145,34),(150,34),(250,13)],
        'Independent flared legs, broad main observatory, smaller top observatory and a long narrow antenna mast; separate profile from Eiffel.',
        ['https://en.tokyotower.co.jp/plan/towerpedia/','https://en.tokyotower.co.jp/maindeck/'],{'height_m':333,'main_deck_m':150,'top_deck_m':250})

def color(g):
    if 'CABLE' in g or 'STAY' in g:return '#bf6137'
    if 'HANGER' in g:return '#468ca5'
    if 'DECK' in g or 'FLOOR' in g:return '#286276'
    if 'PLATFORM' in g:return '#ba633d'
    if 'PIER' in g:return '#8c929a'
    if any(v in g for v in ['DIAGONAL','LATTICE','WEB','LATERAL','BRACE']):return '#8396a1'
    return '#263e53'
def rows(path,header,data):
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(header);w.writerows(data)
def segments(m):return [(m.nodes[a-1],m.nodes[b-1]) for a,b,g in m.members]
def member_style(m,e):return color(e[2]),.65
def elevation(ax,m,title=True):
    seg=[[(p[0],p[2]),(q[0],q[2])] for p,q in segments(m)]
    ax.add_collection(LineCollection(seg,colors=[member_style(m,e)[0] for e in m.members],linewidths=[member_style(m,e)[1] for e in m.members]))
    ax.add_collection(LineCollection([[(p[0],p[2]),(q[0],q[2])] for p,q in m.context],colors='#ae967e',linewidths=.85))
    ax.autoscale();ax.set_aspect('equal',adjustable='box');ax.margins(.04);ax.axis('off')
    if title:ax.set_title(m.name,loc='left',fontsize=13,fontweight='bold',color='#223749')
def export(m):
    out=ROOT/m.slug;out.mkdir(exist_ok=True)
    rows(out/'nodes.csv',['node_id','x_m','y_m','z_m','geometry_status'],[(i,*p,'CONCEPTUAL_INTERPOLATION') for i,p in enumerate(m.nodes,1)])
    rows(out/'members.csv',['member_id','start_node','end_node','group','section_id','material_id'],[(i,a,b,g,'UNASSIGNED','UNASSIGNED') for i,(a,b,g) in enumerate(m.members,1)])
    rows(out/'supports.csv',['node_id','restraint','status'],[(i,'TBD','CONCEPTUAL_SUPPORT_LOCATION_ONLY') for i in m.supports])
    rows(out/'visual_context.csv',['x1_m','y1_m','z1_m','x2_m','y2_m','z2_m','status'],[(*p,*q,'VISUAL_ONLY_NOT_FEM') for p,q in m.context])
    graph=nx.Graph();graph.add_nodes_from(range(1,len(m.nodes)+1));graph.add_edges_from((a,b) for a,b,g in m.members)
    lengths=[math.dist(p,q) for p,q in segments(m)]
    report={'name':m.name,'nodes':len(m.nodes),'members':len(m.members),'components':nx.number_connected_components(graph),'isolated_nodes':len(list(nx.isolates(graph))),'duplicate_pairs':len(m.members)-len(m.edges),'zero_length_members':sum(v<1e-6 for v in lengths),'support_locations':len(m.supports),'finite_coordinates':bool(np.isfinite(m.nodes).all()),'bounds_m':[np.min(m.nodes,axis=0).tolist(),np.max(m.nodes,axis=0).tolist()],'scope':'Incidence and geometric checks only. Crossed lines connect only if they share an exported node ID. Not a stiffness, mechanism, load or stability check.'}
    report['status']='PASS' if report['components']==1 and not report['isolated_nodes'] and not report['zero_length_members'] and report['finite_coordinates'] else 'FAIL'
    (out/'validation.json').write_text(json.dumps(report,indent=2))
    meta={'name':m.name,'changes':m.change,'reference_facts':m.confirmed,'source_urls':m.refs,'assumptions':m.assumptions,'units':'m','coordinates':'Bridges: X along bridge, Y transverse. Millau deck Z=0; other bridge Z is an approximate water-level datum. Towers: Z above ground.','classification':'Landmark-specific conceptual geometry, NOT AS-BUILT / NOT ANALYSIS READY','visual_context':'Separate architectural outlines, excluded from FEM CSV incidence; optional VISUAL_ONLY DXF layer.'}
    (out/'model_metadata.json').write_text(json.dumps(meta,indent=2))
    doc=ezdxf.new('R2010');doc.header['$INSUNITS']=6;space=doc.modelspace()
    for g in sorted({g for a,b,g in m.members}):doc.layers.new(g,dxfattribs={'color':4 if 'DECK' in g else 7})
    for a,b,g in m.members:space.add_line(m.nodes[a-1],m.nodes[b-1],dxfattribs={'layer':g})
    doc.layers.new('VISUAL_ONLY',dxfattribs={'color':8})
    for p,q in m.context:space.add_line(p,q,dxfattribs={'layer':'VISUAL_ONLY'})
    doc.saveas(out/'model_3d.dxf')
    fig=plt.figure(figsize=(15,10),facecolor='#fbfcfd');ax=fig.add_subplot(211,projection='3d')
    ax.add_collection3d(Line3DCollection(segments(m),colors=[member_style(m,e)[0] for e in m.members],linewidths=[member_style(m,e)[1] for e in m.members]))
    if m.context:ax.add_collection3d(Line3DCollection(m.context,colors='#ae967e',linewidths=.8))
    pts=np.array(m.nodes+ [p for pair in m.context for p in pair]);lo=pts.min(0);hi=pts.max(0)
    ax.set(xlim=(lo[0],hi[0]),ylim=(lo[1],hi[1]),zlim=(lo[2],hi[2]));ax.set_box_aspect(np.maximum(hi-lo,1),zoom=2.35 if 'Tower' not in m.name else 1);ax.view_init(18,-72 if 'Tower' not in m.name else -62);ax.set_axis_off()
    for collection in ax.collections:collection.set_clip_on(False)
    elevation(fig.add_subplot(212),m,False)
    fig.suptitle(m.name+' | Photo-informed stick model',fontsize=22,color='#223749',fontweight='bold')
    fig.text(.5,.035,'3D view + true-proportion elevation  |  metres  |  Conceptual geometry; not as-built',ha='center',color='#536778')
    fig.subplots_adjust(top=.94,bottom=.08,hspace=.02);fig.savefig(out/'preview_3d.png',dpi=170);plt.close(fig)
    (out/'README.md').write_text('# '+m.name+'\n\n'+m.change+'\n\n'+m.assumptions+'\n\nSee model_metadata.json for reference facts and source URLs. Coordinates in metres. model_3d.dxf contains 3D LINE entities; hide VISUAL_ONLY to see only the exported node/member model. Supports are locations with restraints TBD. Section/material properties are unassigned. Connectivity PASS does not prove stability or engineering adequacy.\n',encoding='utf-8')
    return report

def main():
    create_models();reports=[]
    for m in MODELS:
        r=export(m);reports.append(r);print(m.name,r['status'],r['nodes'],r['members'],flush=True)
    assert all(r['status']=='PASS' for r in reports), 'Connectivity failure; inspect validation files'
    fig,axes=plt.subplots(4,3,figsize=(18,15),facecolor='#fbfcfd')
    for ax,m in zip(axes.flat,MODELS):elevation(ax,m)
    fig.suptitle('12 ICONIC STRUCTURES / REFINED STICK MODELS',fontsize=23,fontweight='bold',color='#223749',y=.98)
    fig.text(.5,.018,'Landmark-specific geometry  /  Individual panels have independent scales  /  Conceptual, not as-built',ha='center',color='#536778')
    fig.subplots_adjust(top=.94,bottom=.05,wspace=.15,hspace=.24);fig.savefig(ROOT/'collection_preview.png',dpi=180);plt.close(fig)
    (ROOT/'validation_summary.json').write_text(json.dumps(reports,indent=2))
    rows(ROOT/'catalogue.csv',['name','folder','nodes','members','status'],[(m.name,m.slug,r['nodes'],r['members'],r['status']) for m,r in zip(MODELS,reports)])
    text='# Refined iconic structural stick models\n\nAll 12 models have been rebuilt with landmark-specific geometry. Original supplied files are retained separately in ../originals.\n\nOpen collection_preview.png for an overview; each folder contains a 3D DXF, node/member/support CSVs, preview, metadata and validation.\n\n## Changes\n\n'
    for m in MODELS:text+='- **'+m.name+':** '+m.change+'\n'
    text+='\n## Use and limitations\n\nThese are improved visual and topological approximations, not as-built finite-element analysis models. Source-backed dimensions are separated from assumptions in each metadata file. Minor members, exact panel positions and sections require record drawings. Cables are line geometry, not prestressed tension-only elements. Concrete and masonry are schematic. No loads, materials, releases or stiffness checks are supplied. Support locations have restraints TBD. All checks are graph/geometric checks. Crossed members do not connect unless their node IDs coincide.\n\nArchitectural outlines are on the VISUAL_ONLY layer and in visual_context.csv, excluded from the structural incidence CSVs. The Bayonne geometry represents the raised-roadway configuration. Long approach viaducts are omitted except the modeled side/anchor spans. Millau alignment is straight and level; its terrain is not modeled.\n\n## Regenerate\n\nInstall numpy, matplotlib, networkx and ezdxf; run `python generate_models.py`. Outputs use metres. Node/member IDs have been regenerated and do not map to the original IDs.\n'
    (ROOT/'README.md').write_text(text,encoding='utf-8')
    with zipfile.ZipFile(ROOT.parent/'Photo_Refined_12_Iconic_Structural_Models.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in ROOT.rglob('*'):
            if p.is_file() and '__pycache__' not in str(p):z.write(p,p.relative_to(ROOT.parent))

if __name__=='__main__':main()
