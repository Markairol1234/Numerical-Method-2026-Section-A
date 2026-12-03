"""Create local photo/model comparison cards and a browsable source gallery."""
from pathlib import Path
import csv,json,html
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from PIL import Image
ROOT=Path(__file__).resolve().parent
REF=ROOT.parent/'Photo_References'

def draw(ax,folder,transverse,new):
    nodes={int(r['node_id']):(float(r['x_m']),float(r['y_m']),float(r['z_m'])) for r in csv.DictReader((folder/'nodes.csv').open())}
    edges=list(csv.DictReader((folder/'members.csv').open()));lines=[];colors=[];widths=[]
    for edge in edges:
        p,q=[nodes[int(edge[k])] for k in ['start_node','end_node']]
        if transverse and (abs(p[0])>1e-5 or abs(q[0])>1e-5):continue
        index=1 if transverse else 0
        lines.append([(p[index],p[2]),(q[index],q[2])])
        g=edge['group'];z=(p[2]+q[2])/2
        col='#2a536a' if new else '#b0b8c1'
        if new and folder.name=='tokyo_tower':col='#a1b1bc' if any(a<=z<=b for a,b in [(145,155),(185,208),(238,257),(278,294),(314,324)]) else '#d0582e'
        if new and folder.name in ['golden_gate_bridge','forth_bridge']:col='#ad4b34'
        colors.append(col);widths.append(.9 if new and any(k in g for k in ['CHORD','MAIN','TOWER_LEG']) else .5)
    ax.add_collection(LineCollection(lines,colors=colors,linewidths=widths))
    if new:
        context=[]
        for r in csv.DictReader((folder/'visual_context.csv').open()):
            p=tuple(float(r[k]) for k in ['x1_m','y1_m','z1_m']);q=tuple(float(r[k]) for k in ['x2_m','y2_m','z2_m'])
            if transverse and (abs(p[0])>8 or abs(q[0])>8):continue
            index=1 if transverse else 0;context.append([(p[index],p[2]),(q[index],q[2])])
        ax.add_collection(LineCollection(context,colors='#aa947e',linewidths=.7))
    ax.autoscale();ax.set_aspect('equal');ax.margins(.035);ax.axis('off')

def main():
    sources=json.loads((ROOT/'photo_sources.json').read_text());sections=[]
    for p in sources:
        slug=p['structure'];photo=REF/p['local_file']
        if not photo.exists():continue
        title=slug.replace('_',' ').title();transverse=slug in ['golden_gate_bridge','brooklyn_bridge']
        vertical=slug in ['eiffel_tower','tokyo_tower'] or transverse
        fig=plt.figure(figsize=(15,9),facecolor='#fbfcfd')
        if vertical:
            gs=fig.add_gridspec(1,3,width_ratios=[1.35,1,1]);axs=[fig.add_subplot(gs[0,i]) for i in range(3)]
        else:
            gs=fig.add_gridspec(2,2,width_ratios=[1.15,1]);axs=[fig.add_subplot(gs[:,0]),fig.add_subplot(gs[0,1]),fig.add_subplot(gs[1,1])]
        axs[0].imshow(Image.open(photo));axs[0].axis('off')
        draw(axs[1],ROOT.parent/'Improved_12_Models'/slug,transverse,False)
        draw(axs[2],ROOT/slug,transverse,True)
        for ax,label in zip(axs,['REFERENCE PHOTO','PREVIOUS MODEL','PHOTO-INFORMED REVISION']):ax.set_title(label,fontsize=11,color='#526779',pad=15)
        fig.suptitle(title,fontsize=23,fontweight='bold',color='#223749')
        fig.text(.035,.065,p['credit'],fontsize=8,color='#647281')
        fig.text(.035,.04,'Different viewpoints and independent scales. Geometry inferred visually; not a measured photo overlay.',fontsize=10,color='#647281')
        fig.subplots_adjust(top=.88,bottom=.13,left=.03,right=.98,wspace=.14,hspace=.22)
        target=REF/(slug+'_review.png');fig.savefig(target,dpi=150);plt.close(fig)
        sections.append('<section><h2>'+html.escape(title)+'</h2><img loading="lazy" src="'+target.name+'" alt="'+html.escape(title)+' photo and models"><p>'+html.escape(p['observed_features'])+'</p><p>Source: <a href="'+html.escape(p['source_page'],quote=True)+'">'+html.escape(p['credit'])+'</a> · <a href="'+html.escape(p['local_file'],quote=True)+'">Saved photo</a> · <a href="../Photo_Refined_12_Models/'+slug+'/preview_3d.png">3D model preview</a></p></section>')
    page='<!doctype html><meta charset="utf-8"><title>Photo-informed structural models</title><style>body{max-width:1200px;margin:45px auto;padding:0 24px;font:17px/1.6 system-ui;color:#223749;background:#f5f7fa}h1{font-size:34px}section{background:white;padding:25px;margin:35px 0;border-radius:12px}img{width:100%;height:auto}a{color:#14617b}</style><h1>12 structures: photo-informed refinements</h1><p>Reference photos, previous models and new geometry. Downloaded and inspected 13 October 2026. Photos remain the property of their creators. These are conceptual centerline models, not surveyed or analysis-ready FEM models.</p>'+''.join(sections)
    (REF/'INDEX.html').write_text(page,encoding='utf-8');print('Created 12 comparison cards and Photo_References/INDEX.html')

if __name__=='__main__':main()
