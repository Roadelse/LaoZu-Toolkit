"""读取棋盘预制体的单元格、角标和字体引用。
< Last Update @ 2026-11-30 15:39:24 >

CHANGELOG
    - 2026-11-28 从游历底板精灵提取格缝背景色。
    - 2026-11-26 导出空格、扩展按钮、角标和字体字形。
"""

from collections import defaultdict

from PIL import Image


ELEMENT_LABELS = ("金", "木", "水", "火", "土", "雷", "邪", "体")
TYPE_LABELS = ("兵", "剑", "乐", "异", "御", "枪", "刀", "锤", "幡", "斗")
DEPENDENCY_ASSETS = ("prop", "fzcy", "select1_1_1_1")
BOARD_BACKGROUND = "floor_yl_zhi2 1_1"


def prefab_components(env, name: str) -> dict:
    """以游戏对象名和组件类型索引预制体。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 以游戏对象名和组件类型索引预制体。
    """
    container = env.container
    if name not in container:
        raise ValueError(f"找不到棋盘预制体：{name}")
    root = container[name].deref()
    components = defaultdict(list)
    for reader in root.assets_file.objects.values():
        if reader.type.name not in {"MonoBehaviour", "RectTransform"}:
            continue
        obj = reader.parse_as_object()
        if obj.m_GameObject.m_PathID:
            kind = obj.m_Script.deref().peek_name() if reader.type.name == "MonoBehaviour" else reader.type.name
            components[(obj.m_GameObject.deref().peek_name(), kind)].append(reader)
    return components


def sprite_asset(pointer, output) -> tuple:
    """导出独立精灵，同时记录九宫格边缘及原始引用。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 导出独立精灵，同时记录九宫格边缘及原始引用。
    """
    reader = pointer.deref()
    sprite = reader.parse_as_object()
    image = sprite.image.convert("RGBA")
    border = sprite.m_Border
    return image, {"path": output.image(image), "sprite": sprite.m_Name,
                   "provenance": "apk_sprite", "size": list(image.size),
                   "border_lbrt": [border.x, border.y, border.z, border.w],
                   "path_id": str(reader.path_id), "cab": reader.assets_file.name}


def nine_slice(image: Image.Image, border: list, size: tuple[int, int]) -> Image.Image:
    """保留按钮四角，拉伸中心及边缘来匹配格子大小。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 保留按钮四角，拉伸中心及边缘来匹配格子大小。
    """
    left, bottom, right, top = (round(value) for value in border)
    xs = (0, left, image.width - right, image.width)
    ys = (0, top, image.height - bottom, image.height)
    tx = (0, left, size[0] - right, size[0])
    ty = (0, top, size[1] - bottom, size[1])
    canvas = Image.new("RGBA", size)
    for row in range(3):
        for col in range(3):
            piece = image.crop((xs[col], ys[row], xs[col+1], ys[row+1]))
            canvas.paste(piece.resize((tx[col+1]-tx[col], ty[row+1]-ty[row]), Image.Resampling.NEAREST),
                         (tx[col], ty[row]))
    return canvas


def font_digits(reader, output) -> dict:
    """从 TextMeshPro 字体图集导出数字的原始距离场及排版参数。
    < Last Update @ 2026-11-26 15:27:57 >

    CHANGELOG
        - 2026-11-26 从实际使用的 TMP 字体导出字形。
    """
    text = reader.parse_as_object()
    font = text.m_fontAsset.deref()
    data = font.parse_as_dict()
    source = {"name": data["m_Name"], "cab": font.assets_file.name, "path_id": str(font.path_id)}
    images = {}
    glyphs = {glyph["m_Index"]: glyph for glyph in data["m_GlyphTable"]}
    digits = {}
    padding = int(data.get("m_AtlasPadding", 0))
    for character in data["m_CharacterTable"]:
        code = character["m_Unicode"]
        if not 48 <= code <= 57:
            continue
        glyph = glyphs[character["m_GlyphIndex"]]
        atlas_index = glyph["m_AtlasIndex"]
        if atlas_index not in images:
            ref = data["m_AtlasTextures"][atlas_index]
            if ref["m_FileID"] != 0:
                raise ValueError(f"字体 {source['name']} 使用跨文件字体图集")
            atlas = font.assets_file.objects[ref["m_PathID"]].parse_as_object().image.convert("RGBA")
            images[atlas_index] = atlas.getchannel("A")
        atlas = images[atlas_index]
        rect = glyph["m_GlyphRect"]
        x, bottom, width, height = (rect[field] for field in ("m_X", "m_Y", "m_Width", "m_Height"))
        y = atlas.height - bottom - height
        box = (max(0, x - padding), max(0, y - padding),
               min(atlas.width, x + width + padding), min(atlas.height, y + height + padding))
        digits[chr(code)] = {"path": output.image(atlas.crop(box)), "metrics": glyph["m_Metrics"],
                             "glyph_scale": glyph["m_Scale"], "atlas_rect_xywh": [x, bottom, width, height],
                             "padding_ltrb": [x - box[0], y - box[1], box[2] - x - width, box[3] - y - height]}
    material = text.m_sharedMaterial.deref()
    properties = material.parse_as_dict()["m_SavedProperties"]
    floats = dict(properties["m_Floats"])
    style_fields = ("_FaceDilate", "_OutlineWidth", "_OutlineSoftness", "_GradientScale",
                    "_WeightNormal", "_WeightBold")
    return {"rendering": "textmeshpro_dynamic", "glyph_encoding": "alpha_distance_field",
            "provenance": "apk_font_atlas", "font": source, "font_size": text.m_fontSize,
            "default_text": text.m_text, "material": material.peek_name(),
            "material_values": {k: floats[k] for k in style_fields if k in floats},
            "face_metrics": {k: data["m_FaceInfo"].get(k) for k in ("m_PointSize", "m_Scale", "m_LineHeight", "m_Baseline")},
            "digits": dict(sorted(digits.items())),
            "missing_digits": sorted(set("0123456789") - digits.keys())}


def board_images(apk, output) -> dict:
    """按预制体引用导出三种空格与装备 UI 元件。
    < Last Update @ 2026-11-30 15:39:24 >

    CHANGELOG
        - 2026-11-30 按游戏格状态导出旋涡空格、平坦锁格和扩展锁格。
        - 2026-11-28 记录游历底板源精灵及其不透明中心颜色。
        - 2026-11-26 解析棋盘及装备预制体上的资源引用。
    """
    names = ["uibagcomponent", "equipitem", BOARD_BACKGROUND, *DEPENDENCY_ASSETS]
    env = apk.load(apk.dependency_bundles(names))
    bag = prefab_components(env, "uibagcomponent")
    equipment = prefab_components(env, "equipitem")
    board_reader = env.container[BOARD_BACKGROUND].deref()
    board_sprite = board_reader.parse_as_object()
    board_image = board_sprite.image.convert("RGBA")
    rgb_sample = (board_image.width // 2, board_image.height // 2)
    r, g, b, alpha = board_image.getpixel(rgb_sample)
    if alpha != 255:
        raise ValueError("游历底板精灵的中心像素不透明度已改变")
    background = {"rgb": [r, g, b], "sample_xy": list(rgb_sample), "source": "apk_sprite",
                  "sprite": board_sprite.m_Name, "path_id": str(board_reader.path_id),
                  "cab": board_reader.assets_file.name}

    def image_ref(components, name):
        """取得指定对象的默认图层。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 取得指定对象的默认图层。
        """
        return components[(name, "Image")][0].parse_as_object().m_Sprite

    def switch_refs(components, name, kind):
        """按切换器顺序取得角标图层。
        < Last Update @ 2026-11-26 15:27:57 >

        CHANGELOG
            - 2026-11-26 按切换器顺序取得角标图层。
        """
        return components[(name, kind)][0].parse_as_object().SpriteList

    locked_background, locked_entry = sprite_asset(image_ref(bag, "bg"), output)
    backgrounds = switch_refs(bag, "icon", "SpriteSwitcher")
    _, available_entry = sprite_asset(backgrounds[0], output)
    button, button_entry = sprite_asset(image_ref(bag, "UnlockBtn"), output)
    plus, plus_entry = sprite_asset(image_ref(bag, "add"), output)
    grid = bag[("GridRoot", "GridLayoutGroup")][0].parse_as_dict()
    tile_size = tuple(round(grid["m_CellSize"][axis]) for axis in ("x", "y"))
    glyph_anchor = bag[("add", "RectTransform")][0].parse_as_dict()
    plus_size = tuple(round(glyph_anchor["m_SizeDelta"][axis]) for axis in ("x", "y"))
    if glyph_anchor["m_AnchoredPosition"] != {"x": 0.0, "y": 0.0}:
        raise ValueError("扩展加号在当前版本中不再居中")
    panel = locked_background.resize(tile_size, Image.Resampling.LANCZOS)
    panel.alpha_composite(nine_slice(button, button_entry["border_lbrt"], tile_size))
    panel.alpha_composite(plus.resize(plus_size, Image.Resampling.LANCZOS),
                          tuple((size - mark) // 2 for size, mark in zip(tile_size, plus_size)))
    expandable_entry = {"path": output.image(panel), "provenance": "apk_prefab_composite",
                        "layers": [locked_entry, button_entry, plus_entry], "size": list(tile_size)}

    elements = switch_refs(equipment, "Prop_TechniqueIcon", "UISpriteSwitcher")
    types = switch_refs(equipment, "Prop_WeaponIcon", "UISpriteSwitcher")
    flames = switch_refs(equipment, "AwakeBg", "UISpriteSwitcher")
    variants = switch_refs(equipment, "ResonBg", "SpriteSwitcher")
    resonance = font_digits(equipment[("Reson", "TextMeshProUGUI")][0], output)
    resonance["background"] = sprite_asset(image_ref(equipment, "ResonBg"), output)[1]
    resonance["prefab_alternative_sprites"] = {
        str(i): sprite_asset(p, output)[1] for i, p in enumerate(variants[1:], 1)
    }
    awakening = font_digits(equipment[("AwakeLevel", "TextMeshProUGUI")][0], output)
    awakening["flames"] = {str(i): sprite_asset(p, output)[1] for i, p in enumerate(flames)}
    return {"layout": {"cell_size": list(tile_size), "spacing": [grid["m_Spacing"][key] for key in ("x", "y")],
                       "columns": grid["m_ConstraintCount"], "source": "UIBagComponent/GridLayoutGroup"},
            "background": background,
            "empty_cells": {"available_empty": available_entry, "unavailable": locked_entry,
                            "expandable": expandable_entry},
            "equipment_backgrounds": {label: sprite_asset(p, output)[1]
                                      for label, p in zip(("green", "blue", "purple", "gold", "red", "rainbow"),
                                                          backgrounds[1:], strict=True)},
            "markers": {"element": {label: sprite_asset(p, output)[1]
                                   for label, p in zip(ELEMENT_LABELS, elements[1:], strict=True)},
                        "type": {label: sprite_asset(p, output)[1]
                                 for label, p in zip(TYPE_LABELS, types[1:], strict=True)},
                        "resonance": resonance, "awakening": awakening}}
