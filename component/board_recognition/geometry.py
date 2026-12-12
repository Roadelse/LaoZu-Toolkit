"""颜色差方法注册、候选选择与独立几何契约复检。

< Last Update @ 2026-10-13 21:28:16 >

CHANGELOG
  - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
  - 2026-10-13  外围像素归单元格并保留原棋盘范围。
  - 2026-10-13  实现颜色差识别及底板／间隙契约。
"""
from time import perf_counter
from .colordiff import ColorDiffConfig, recognize
from .range_verification import verify_ranges

GEOMETRY_VERSION = "0.4.0"
METHODS={'colordiff':recognize}


def grid_document(image, grid):
    """生成底板与间隙明确分离的定位文档。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  外围像素归单元格并保留原棋盘范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    return {'schema_version':4,'status':'ok','image':{'width':image.shape[1],'height':image.shape[0],
            'coordinate_system':'source-pixel-edges'},'board':grid.to_dict(),'cells':grid.cells(),'gaps':grid.gaps()}


def recognize_board(image, method='colordiff', config=None):
    """只接受有颜色几何证据且符合独立范围检验的候选。

    < Last Update @ 2026-10-13 21:28:16 >

    CHANGELOG
      - 2026-10-13  统一全部单元格尺寸并由内部间隙推导最终范围。
      - 2026-10-13  外围像素归单元格并保留原棋盘范围。
      - 2026-10-13  实现颜色差识别及底板／间隙契约。
    """
    if method not in METHODS: raise ValueError(f'Unsupported method: {method}')
    config=config or ColorDiffConfig(); started=perf_counter(); detection=METHODS[method](image,config)
    candidates=[]
    for index,candidate in enumerate(detection['candidates'],1):
        document=grid_document(image,candidate['grid'])
        for gap_region in document['gaps']:
            fit=candidate['evidence']['vertical_fit' if gap_region['axis']=='vertical' else 'horizontal_fit']
            observation=next((o for index,o in zip(fit['indices'],fit['observations']) if index==gap_region['index']),None)
            gap_region['center_source']='observed-fit' if observation else 'equal-spacing-inference'
            gap_region['width_source']='shared-median-of-observed-strips'
            gap_region['observation']=observation
        verification=verify_ranges(document,image.shape[1],image.shape[0],config.layout)
        candidates.append({'id':index,'board':document['board'],'cells':document['cells'],'gaps':document['gaps'],
                           'score':candidate['score'],'evidence':candidate['evidence'],'verification':verification})
    passed=[c for c in candidates if c['verification']['status']=='pass']
    gap=passed[0]['score']-passed[1]['score'] if len(passed)>1 else None
    if passed and (gap is None or gap>=config.ambiguity_gap): status,reasons='ok',[]
    elif passed: status,reasons='ambiguous',['COMPETING_COLOR_GRID_HYPOTHESES']
    else: status,reasons='not_found',['NO_SUPPORTED_COLOR_GRID']
    selected=passed[0] if status=='ok' else None
    document={'schema_version':4,'status':status,
              'image':{'width':image.shape[1],'height':image.shape[0],'coordinate_system':'source-pixel-edges'},
              'algorithm':{'method':method,'version':GEOMETRY_VERSION,'parameters':config.to_dict()},
              'board':selected['board'] if selected else None,'cells':selected['cells'] if selected else [],
              'gaps':selected['gaps'] if selected else [],'candidates':candidates,'reasons':reasons,
              'diagnostics':detection['diagnostics'],
              'selection':{'candidate_id':selected['id'] if selected else None,'runner_up_gap':gap,
                           'scope':'retained color/scan hypotheses; not exhaustive'},
              'timing_ms':{'detection':detection['timing_ms'],'analysis':(perf_counter()-started)*1000}}
    document['verification']=selected['verification'] if selected else {'status':'not_applicable','reasons':['NO_CONFIRMED_BOARD']}
    return document
