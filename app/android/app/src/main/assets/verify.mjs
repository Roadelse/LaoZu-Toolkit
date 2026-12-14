// Fast path for a closed inventory. Any missing template or uncertain match
// sends this same screenshot through the full recognition worker.
import {observe,plan} from "./planner.mjs";

const identity = i => i.equipment_id + "/" + i.awakening;
const rect = boxes => [Math.min(...boxes.map(b=>b[0])), Math.min(...boxes.map(b=>b[1])),
  Math.max(...boxes.map(b=>b[2])), Math.max(...boxes.map(b=>b[3]))];
const shift = ([l,t,r,b],x,y) => [l+x,t+y,r+x,b+y];
const overlaps = (a,b) => a[0]<b[2]-3 && a[2]>b[0]+3 && a[1]<b[3]-3 && a[3]>b[1]+3;

async function pixels(file) {
  if (file instanceof ImageData) return file;
  const bitmap = await createImageBitmap(file);
  const {width,height} = bitmap;
  try {
    const canvas = new OffscreenCanvas(width,height);
    const ctx = canvas.getContext("2d",{willReadFrequently:true});
    ctx.drawImage(bitmap,0,0);
    return {width,height,data:ctx.getImageData(0,0,width,height).data};
  } finally { bitmap.close(); }
}

// Retain sparse RGB samples from every tile, including markers and resonance.
function sample(image,[l,t,r,b]) {
  const points = [];
  for (let y=0;y<14;y++) for (let x=0;x<14;x++) {
    const dx=Math.floor((x+0.5)*(r-l)/14), dy=Math.floor((y+0.5)*(b-t)/14);
    const p=4*((t+dy)*image.width+l+dx);
    points.push([4*(dy*image.width+dx),image.data[p],image.data[p+1],image.data[p+2]]);
  }
  return points;
}

function loss(image,points,x,y,stride=1) {
  const start = 4*(y*image.width+x);
  let error=0;
  for (let n=0;n<points.length;n+=stride) {
    const point=points[n], p=start+point[0];
    error+=Math.abs(image.data[p]-point[1])+Math.abs(image.data[p+1]-point[2])+Math.abs(image.data[p+2]-point[3]);
  }
  return error/(3*Math.ceil(points.length/stride));
}

export async function templates(file,view) {
  const image = await pixels(file);
  const known = new Map(), locked = new Map();
  const empty=[];
  let centerY;
  for (const c of view.grid) {
    if (c.state==="available_empty") empty.push(sample(image,c.bounds));
    if (c.state==="unavailable") locked.set(String([c.row,c.col]),[sample(image,c.bounds)]);
  }
  for (const item of view.items) {
    // Do not infer an awakening level from a visually similar duplicate.
    if (view.items.some(i=>i.equipment_id===item.equipment_id && i.awakening!==item.awakening)) return null;
    const bounds=rect(item.cells);
    if (!item.at.length) centerY=Math.round((bounds[1]+bounds[3])/2);
    if (!known.has(identity(item))) known.set(identity(item),[]);
    known.get(identity(item)).push({bounds,boxes:item.cells,tiles:item.cells.map(box=>sample(image,box))});
  }
  return {width:image.width,height:image.height,known,empty,locked,centerY,count:view.items.length};
}

function locate(image,ref,centerY,taken) {
  if (!centerY) return null;
  const [l,t,r,b]=ref.bounds;
  const y=centerY-Math.round((t+b)/2);
  const [x0,y0]=ref.boxes[0];
  const candidates=[];
  for (let dx=-l;dx<=image.width-r;dx+=2) {
    const score=loss(image,ref.tiles[0],x0+dx,y0+y,9);
    if (score<34) candidates.push([score,dx]);
  }
  candidates.sort((a,b)=>a[0]-b[0]);
  let best=16, result=null;
  for (const [,dx] of candidates.slice(0,16)) {
    for (let x=dx-1;x<=dx+1;x++) for (let dy=y-3;dy<=y+3;dy++) {
      const box=shift(ref.bounds,x,dy);
      if (box[0]<0 || box[2]>image.width || box[1]<0 || box[3]>image.height ||
          taken.some(other=>overlaps(box,other))) continue;
      const boxes=ref.boxes.map(c=>shift(c,x,dy));
      const score=Math.max(...boxes.map(([a,b],i)=>loss(image,ref.tiles[i],a,b)));
      if (score<best) { best=score; result=boxes; }
    }
  }
  if (result) taken.push(rect(result));
  return result;
}

export async function verify(file,cache,current,move,target,stats) {
  if (!cache || current.items.length!==cache.count || move?.blockers.length>1) return null;
  const predicted=current.items.map(i=>{
    if (i===move?.item) return {...i,at:move.goal?.at ?? []};
    if (move?.blockers.includes(i)) return {...i,at:move.kind==="swap" ? move.item.at : []};
    return i;
  });
  const started=performance.now();
  const image=await pixels(file);
  stats["快速解码"]=performance.now()-started;
  if (image.width!==cache.width || image.height!==cache.height) return null;
  const grid=new Map(current.grid.map(c=>[String([c.row,c.col]),c.bounds]));
  const occupied=new Map(), items=[], taken=[];
  for (const item of predicted) {
    const ref=cache.known.get(identity(item));
    if (!ref) return null;
    if (item.at.length) {
      const cells=item.at.map(rc=>grid.get(String(rc)));
      item.at.forEach((rc,n)=>occupied.set(String(rc),ref.map(r=>r.tiles[n])));
      items.push({...item,source:"inside",cells});
    }
  }
  const boardStart=performance.now();
  const matched=current.grid.every(({row,col,bounds:[x,y]})=>{
    const id=String([row,col]);
    const samples=cache.locked.get(id) ?? occupied.get(id) ?? cache.empty;
    for (const points of samples) {
      for (const dx of [0,-1,1,-2,2]) for (const dy of [0,-1,1,-2,2]) {
        if (loss(image,points,x+dx,y+dy)<15) return true;
      }
    }
    return false;
  });
  stats["棋盘抽样校验"]=performance.now()-boardStart;
  if (!matched) return null;
  const stripStart=performance.now();
  for (const item of predicted.filter(i=>!i.at.length)) {
    let cells;
    for (const ref of cache.known.get(identity(item))) {
      cells=locate(image,ref,cache.centerY,taken);
      if (cells) break;
    }
    stats["上方装备定位"]=performance.now()-stripStart;
    if (!cells) return null;
    items.push({...item,source:"outside",cells});
  }
  const cells=current.grid.map(c=>({...c,state:c.state==="unavailable" ? c.state :
    occupied.has(String([c.row,c.col])) ? "occupied" : "available_empty"}));
  const frame=observe({can_optimize:true,status:"ok",image,board:{cells},items});
  return plan(frame,target).done ? null : frame;
}
