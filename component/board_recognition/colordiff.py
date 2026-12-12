"""背景色扫描、局部窄格缝测量及整数网格补全，不使用 Hough。

< Last Update @ 2026-10-13 21:28:16 >

CHANGELOG
  - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
  - 2026-10-13  外围像素归单元格并保留原棋盘范围。
  - 2026-10-13  实现颜色差识别及底板／间隙契约。
"""
from dataclasses import asdict, dataclass, field
from time import perf_counter
import math
import cv2
import numpy as np
from .contract import Grid
from .range_verification import RangeConfig


@dataclass(frozen=True)
class ColorDiffConfig:
    """背景颜色、扫描窗口和证据容差；数值为首版可配置实验参数。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    layout: RangeConfig = field(default_factory=RangeConfig)
    background_rgb: tuple = (114, 100, 74)
    color_threshold: float = 50.
    white_fraction: float = .98
    scan_center_fraction: float = .40
    scan_top_fraction: float = .40
    side_scan_min_fraction: float = .50
    side_scan_max_fraction: float = .70
    max_gap_fraction: float = .025
    min_fragment_length: int = 16
    fit_tolerance_fraction: float = .045
    min_observed_lines: int = 3
    max_axis_candidates: int = 24
    max_candidates: int = 12
    min_expansion_white_fraction: float = .80
    ambiguity_gap: float = .04

    def __post_init__(self):
        """配置非法时明确报错。

        < Last Update @ 2026-10-13 10:53:00 >

        CHANGELOG
          - 2026-10-13  实现颜色差识别及底板／间隙契约。
        """
        if isinstance(self.layout,dict): object.__setattr__(self,'layout',RangeConfig(**self.layout))
        if not isinstance(self.layout,RangeConfig): raise ValueError('layout must be a RangeConfig object')
        if len(self.background_rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in self.background_rgb):
            raise ValueError('background_rgb must contain three integer RGB channels')
        for key,value in asdict(self).items():
            if key in ('background_rgb','layout'): continue
            if type(value) not in (int,float) or not math.isfinite(value) or value <= 0:
                raise ValueError(f'{key} must be finite and positive')
            if key.endswith('fraction') and value > 1:
                raise ValueError(f'{key} must be at most 1')
        for key in ('min_fragment_length','min_observed_lines','max_axis_candidates','max_candidates'):
            if type(getattr(self,key)) is not int: raise ValueError(f'{key} must be an integer')
        if self.side_scan_min_fraction >= self.side_scan_max_fraction or self.scan_center_fraction >= 1:
            raise ValueError('Invalid scan window')

    def to_dict(self):
        """输出完整参数。

        < Last Update @ 2026-10-13 10:53:00 >

        CHANGELOG
          - 2026-10-13  实现颜色差识别及底板／间隙契约。
        """
        return asdict(self)


def background_mask(image, config):
    """直接以原图 RGB 色差二值化，白色表示接近背景。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    rgb = image[:,:,::-1].astype(np.float32)
    distances = np.linalg.norm(rgb - np.asarray(config.background_rgb,np.float32),axis=2)
    return distances <= config.color_threshold


def runs(values):
    """返回连续 true 的半开区间。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    changes = np.diff(np.r_[False,values,False].astype(np.int8))
    return list(zip(np.flatnonzero(changes==1).tolist(),np.flatnonzero(changes==-1).tolist()))


def scan_bands(mask, config):
    """保留全部外围候选带，不在第一条白带停止。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    h,w = mask.shape; half = config.scan_center_fraction/2
    xs=(int((.5-half)*w),int((.5+half)*w))
    ys=(int(config.side_scan_min_fraction*h),int(config.side_scan_max_fraction*h))
    horizontal = mask[:,xs[0]:xs[1]].mean(axis=1)
    vertical = mask[ys[0]:ys[1],:].mean(axis=0)
    hb = runs(horizontal >= config.white_fraction); vb=runs(vertical >= config.white_fraction)
    return {'horizontal': [{'start':a,'end':b,'mean_white':float(horizontal[a:b].mean())} for a,b in hb if b-a>=2],
            'vertical': [{'start':a,'end':b,'mean_white':float(vertical[a:b].mean())} for a,b in vb if b-a>=2],
            'windows': {'horizontal_x':list(xs),'vertical_y':list(ys)}}


def gap_observations(mask, roi, axis, config):
    """沿横截面寻找窄白带，汇总中心、厚度及连续可见片段。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    left,top,right,bottom=map(int,roi)
    patch=mask[top:bottom,left:right]
    # rows along each gap, columns across it
    if axis=='horizontal': patch=patch.T
    offset=left if axis=='vertical' else top
    tangent_offset=top if axis=='vertical' else left
    max_width=max(3,round(min(mask.shape)*config.max_gap_fraction))
    samples=[]
    for tangent,line in enumerate(patch):
        for a,b in runs(line):
            if a==0 or b==len(line) or b-a>max_width or b-a<2: continue
            if line[max(0,a-3):a].mean()>.34 or line[b:min(len(line),b+3)].mean()>.34: continue
            samples.append(((a+b)/2+offset,tangent+tangent_offset,b-a))
    if not samples: return []
    histogram=np.zeros(mask.shape[1] if axis=='vertical' else mask.shape[0],np.float32)
    for coordinate,_,_ in samples: histogram[min(len(histogram)-1,round(coordinate))]+=1
    smooth=np.convolve(histogram,[.25,.5,.25],mode='same')
    peak_indices=np.flatnonzero((smooth>=np.r_[0,smooth[:-1]]) & (smooth>np.r_[smooth[1:],0]) & (smooth>=config.min_fragment_length/4))
    peaks=[]
    for index in sorted(peak_indices,key=lambda i:smooth[i],reverse=True):
        if any(abs(index-j)<4 for j in peaks): continue
        peaks.append(int(index))
        if len(peaks)>=80: break
    observations=[]
    data=np.asarray(samples)
    for peak in sorted(peaks):
        group=data[np.abs(data[:,0]-peak)<=2]
        tangents=np.unique(group[:,1].astype(int))
        fragments=runs(np.isin(np.arange(tangents.min(),tangents.max()+1),tangents))
        longest=max(b-a for a,b in fragments)
        if longest<config.min_fragment_length: continue
        observations.append({'coordinate':float(np.median(group[:,0])), 'width':float(np.median(group[:,2])),
                             'support':len(tangents),'longest_fragment':int(longest),
                             'fragments':[[a+int(tangents.min()),b+int(tangents.min())] for a,b in fragments if b-a>=config.min_fragment_length]})
    return observations


def fit_axis(observations, count, extent, pitch_min, pitch_max, origin_min, origin_max, config):
    """由观测差值及整数间隔提出周期，拟合原点并保留不同相位。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    if len(observations)<config.min_observed_lines: return []
    coordinates=np.array([o['coordinate'] for o in observations]); weights=np.sqrt([o['support'] for o in observations])
    pitches=[]
    for i,a in enumerate(coordinates):
        for b in coordinates[i+1:]:
            for steps in range(1,count):
                p=(b-a)/steps
                if pitch_min<=p<=pitch_max and not any(abs(p-q)<.4 for q in pitches): pitches.append(float(p))
    candidates=[]
    for pitch in pitches:
        tolerance=max(2.,pitch*config.fit_tolerance_fraction)
        for coord in coordinates:
            for index in range(1,count):
                origin=coord-index*pitch
                if origin<origin_min or origin>origin_max or origin+count*pitch>extent: continue
                expected=origin+np.arange(1,count)*pitch
                nearest=np.abs(expected[:,None]-coordinates).argmin(axis=1)
                error=coordinates[nearest]-expected; keep=np.abs(error)<=tolerance
                if keep.sum()<config.min_observed_lines: continue
                indices=np.arange(1,count)[keep]; measured=coordinates[nearest[keep]]; ww=weights[nearest[keep]]
                A=np.column_stack([np.ones(len(indices)),indices]); refined=np.linalg.lstsq(A*ww[:,None],measured*ww,rcond=None)[0]
                x,p=map(float,refined)
                if not pitch_min<=p<=pitch_max or not origin_min<=x<=origin_max or x+count*p>extent: continue
                for _ in range(2):
                    expected=x+np.arange(1,count)*p
                    nearest=np.abs(expected[:,None]-coordinates).argmin(axis=1)
                    keep=np.abs(coordinates[nearest]-expected)<=tolerance
                    indices=np.arange(1,count)[keep]; measured=coordinates[nearest[keep]]; ww=weights[nearest[keep]]
                    if len(indices)<config.min_observed_lines: break
                    A=np.column_stack([np.ones(len(indices)),indices])
                    x,p=map(float,np.linalg.lstsq(A*ww[:,None],measured*ww,rcond=None)[0])
                if len(indices)<config.min_observed_lines: continue
                if not pitch_min<=p<=pitch_max or not origin_min<=x<=origin_max or x+count*p>extent: continue
                residual=measured-(x+indices*p)
                if abs(residual).max()>tolerance: continue
                selected=[observations[i] for i in nearest[keep]]
                thickness=float(np.median([o['width'] for o in selected]))
                score=float(sum(o['support'] for o in selected)/max(1,count-1))
                candidate={'origin':x,'pitch':p,'gap':thickness,'score':score,'observed_lines':len(selected),
                           'residual_max':float(abs(residual).max()),'observations':selected,
                           'indices':indices.tolist()}
                duplicate=next((c for c in candidates if abs(x-c['origin'])<tolerance and abs(p-c['pitch'])*count<tolerance),None)
                if duplicate is not None:
                    if duplicate['score']>=candidate['score']: continue
                    candidates.remove(duplicate)
                candidates.append(candidate)
    return sorted(candidates,key=lambda c:c['score'],reverse=True)[:config.max_axis_candidates]


def white_coverage(mask, bounds):
    """按原图像素中心采样区域的背景占比。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    h,w=mask.shape; l,t,r,b=bounds
    l,r=max(0,math.ceil(l-.5)),min(w,math.ceil(r-.5)); t,b=max(0,math.ceil(t-.5)),min(h,math.ceil(b-.5))
    return float(mask[t:b,l:r].mean()) if r>l and b>t else 0.


def outer_support(mask, grid):
    """外围四边分别测量，允许两个像素的采样偏移。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    z=grid.to_dict()['bounds']; result={}
    for side in ('left','right','top','bottom'):
        samples=[]
        for offset in (-2,-1,0,1,2):
            if side in ('left','right'):
                coordinate=z[side]+offset
                bounds=(coordinate-.5,z['top'],coordinate+.5,z['bottom'])
            else:
                coordinate=z[side]+offset
                bounds=(z['left'],coordinate-.5,z['right'],coordinate+.5)
            samples.append(white_coverage(mask,bounds))
        result[side]=max(samples)
    return result


def align_coarse_box(grid, bands, mask, config):
    """匹配扫描内沿与连续行列范围，并验证整行整列外扩的背景证据。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  外围像素归单元格并保留原棋盘范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    b=grid.to_dict(); x,y,px,py=grid.x,grid.y,grid.pitch_x,grid.pitch_y
    supplemental={'vertical':[],'horizontal':[]}
    for row in range(6):
        a=max(0,int(y+(row+.2)*py)); z=min(mask.shape[0],int(y+(row+.8)*py))
        if z>a:
            for start,end in runs(mask[a:z,:].mean(axis=0)>=config.white_fraction):
                if end-start>=2: supplemental['vertical'].append({'start':start,'end':end,'window':[a,z],'row':row+1})
    for col in range(7):
        a=max(0,int(x+(col+.2)*px)); z=min(mask.shape[1],int(x+(col+.8)*px))
        if z>a:
            for start,end in runs(mask[:,a:z].mean(axis=1)>=config.white_fraction):
                if end-start>=2: supplemental['horizontal'].append({'start':start,'end':end,'window':[a,z],'col':col+1})
    all_vertical=bands['vertical']+supplemental['vertical']
    all_horizontal=bands['horizontal']+supplemental['horizontal']
    axis_matches=[]
    for axis,count,origin,pitch,gap,starts,ends in [
        ('x',7,x,px,grid.gap_x,[a['end'] for a in all_vertical],[a['start'] for a in all_vertical]),
        ('y',6,y,py,grid.gap_y,[a['end'] for a in all_horizontal],[a['start'] for a in all_horizontal])]:
        tolerance=max(3.,pitch*.07); options=[]
        for first in range(count):
            start=origin+first*pitch
            a=min(starts,key=lambda v:abs(v-start)) if starts else None
            if a is None or abs(a-start)>tolerance: continue
            for last in range(first,count):
                end=origin+(last+1)*pitch-gap
                z=min(ends,key=lambda v:abs(v-end)) if ends else None
                if z is None or abs(z-end)>tolerance: continue
                options.append({'first':first,'last':last,'start':a,'end':z,
                                'error':abs(a-start)+abs(z-end),'count':last-first+1})
        if not options: return None
        axis_matches.append(sorted(options,key=lambda v:(-v['count'],v['error'])))
    choices=[]; content=b['bounds']
    for xm in axis_matches[0][:4]:
        for ym in axis_matches[1][:4]:
            coarse={'left':xm['start'],'top':ym['start'],'right':xm['end'],'bottom':ym['end']}
            added=[]
            for side,number in [('left',xm['first']),('right',6-xm['last']),('top',ym['first']),('bottom',5-ym['last'])]:
                if not number: continue
                if side=='left': region=(content['left'],content['top'],x+xm['first']*px-grid.gap_x/2,content['bottom'])
                elif side=='right': region=(x+(xm['last']+1)*px-grid.gap_x/2,content['top'],content['right'],content['bottom'])
                elif side=='top': region=(content['left'],content['top'],content['right'],y+ym['first']*py-grid.gap_y/2)
                else: region=(content['left'],y+(ym['last']+1)*py-grid.gap_y/2,content['right'],content['bottom'])
                fraction=white_coverage(mask,region)
                added.append({'side':side,'cells':number,'bounds':list(region),'white_fraction':fraction})
            if any(a['white_fraction']<config.min_expansion_white_fraction for a in added): continue
            choices.append({'box':coarse,'rows':ym['count'],'cols':xm['count'],'expansions':added,
                            'alignment_error':xm['error']/px+ym['error']/py,'supplemental_scan_bands':supplemental})
    return min(choices,key=lambda c:(-(c['rows']*c['cols']),c['alignment_error'])) if choices else None


def line_coverages(fit, tangent_start, tangent_end):
    """仅统计候选棋盘内的连续格缝证据，排除 ROI 外围界面支持。

    < Last Update @ 2026-10-13 10:53:00 >

    CHANGELOG
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    return [sum(max(0,min(b,tangent_end)-max(a,tangent_start)) for a,b in o['fragments'])/(tangent_end-tangent_start)
            for o in fit['observations']]


def recognize(image, config):
    """从原图独立生成颜色差候选及可审阅证据。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    started=perf_counter(); h,w=image.shape[:2]; mask=background_mask(image,config); bands=scan_bands(mask,config)
    roi=(max(0,int(.02*w)),int(config.scan_top_fraction*h),min(w,int(.98*w)),int((1-config.layout.min_bottom_margin_fraction)*h))
    vertical=gap_observations(mask,roi,'vertical',config); horizontal=gap_observations(mask,roi,'horizontal',config)
    xfits=fit_axis(vertical,7,w,config.layout.min_width_fraction*w/7,w/7,0,(1-config.layout.min_width_fraction)*w,config)
    yfits=fit_axis(horizontal,6,h,config.layout.min_width_fraction*w/7/(config.layout.max_cell_aspect+.05),w/7*(config.layout.max_cell_aspect+.05),config.layout.min_top_fraction*h,config.layout.max_top_fraction*h,config)
    candidates=[]; rejected={}
    for xf in xfits:
        for yf in yfits:
            grid=Grid(xf['origin']+xf['gap']/2,yf['origin']+yf['gap']/2,xf['pitch'],yf['pitch'],xf['gap'],yf['gap'])
            if not grid.in_bounds(w,h): continue
            cell_aspect=max(grid.pitch_x-grid.gap_x,grid.pitch_y-grid.gap_y)/min(grid.pitch_x-grid.gap_x,grid.pitch_y-grid.gap_y)
            final_bounds=grid.to_dict()['bounds']
            board_width=final_bounds['right']-final_bounds['left']
            board_height=final_bounds['bottom']-final_bounds['top']
            left,right=final_bounds['left'],w-final_bounds['right']
            if (board_width/w<config.layout.min_width_fraction or cell_aspect>config.layout.max_cell_aspect or max(left,right)>config.layout.max_margin_ratio*min(left,right)
                    or not config.layout.min_height_fraction < board_height/h < config.layout.max_height_fraction or not config.layout.min_bottom_margin_fraction <= (h-final_bounds['bottom'])/h <= config.layout.max_bottom_margin_fraction):
                rejected['LAYOUT_RANGE_MISMATCH']=rejected.get('LAYOUT_RANGE_MISMATCH',0)+1; continue
            vertical_coverages=line_coverages(xf,final_bounds['top'],final_bounds['bottom'])
            horizontal_coverages=line_coverages(yf,final_bounds['left'],final_bounds['right'])
            if (sum(v*board_height>=config.min_fragment_length for v in vertical_coverages)<config.min_observed_lines
                    or sum(v*board_width>=config.min_fragment_length for v in horizontal_coverages)<config.min_observed_lines):
                rejected['LOCAL_GAP_SUPPORT_INSUFFICIENT']=rejected.get('LOCAL_GAP_SUPPORT_INSUFFICIENT',0)+1; continue
            coarse=align_coarse_box(grid,bands,mask,config)
            if coarse is None:
                rejected['NO_SCAN_BOX_OR_EXPANSION_SUPPORT']=rejected.get('NO_SCAN_BOX_OR_EXPANSION_SUPPORT',0)+1; continue
            peripheral=outer_support(mask,grid)
            if min(peripheral.values()) < .75:
                rejected['OUTER_BACKGROUND_INSUFFICIENT']=rejected.get('OUTER_BACKGROUND_INSUFFICIENT',0)+1; continue
            score=(sum(vertical_coverages)/6+sum(horizontal_coverages)/5
                   +.5*(xf['observed_lines']/6+yf['observed_lines']/5)
                   +.5*sum(peripheral.values())/4-.15*coarse['alignment_error'])
            evidence={'vertical_fit':xf,'horizontal_fit':yf,'outer_background':peripheral,'coarse':coarse,
                      'vertical_line_coverages':vertical_coverages,'horizontal_line_coverages':horizontal_coverages}
            candidate={'grid':grid,'score':score,'evidence':evidence}
            duplicate=next((c for c in candidates if max(abs(grid.x-c['grid'].x)/grid.pitch_x,
                        abs(grid.y-c['grid'].y)/grid.pitch_y,7*abs(grid.pitch_x-c['grid'].pitch_x)/grid.pitch_x,
                        6*abs(grid.pitch_y-c['grid'].pitch_y)/grid.pitch_y)<.10),None)
            if duplicate:
                if duplicate['score']>=score: continue
                candidates.remove(duplicate)
            candidates.append(candidate)
    candidates.sort(key=lambda c:c['score'],reverse=True)
    return {'candidates':candidates[:config.max_candidates], 'mask':mask,
            'diagnostics':{'scan_bands':bands,'roi':list(roi),'vertical_observations':vertical,
                           'horizontal_observations':horizontal,'vertical_hypotheses':len(xfits),
                           'horizontal_hypotheses':len(yfits),'rejected_counts':rejected,
                           'search_complete':False}, 'timing_ms':(perf_counter()-started)*1000}
