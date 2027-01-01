import unreal as ue

mat = ue.AssetToolsHelpers.get_asset_tools().create_asset(
    "RouteColor", "/Game/Check", ue.Material, ue.MaterialFactoryNew())
mat.set_editor_property("two_sided", True)
mat.set_editor_property("shading_model", ue.MaterialShadingModel.MSM_UNLIT)
lib = ue.MaterialEditingLibrary
node = lib.create_material_expression(mat, ue.MaterialExpressionVertexColor)
assert lib.connect_material_property(node, "", ue.MaterialProperty.MP_EMISSIVE_COLOR)
assert ue.EditorAssetLibrary.save_loaded_asset(mat)
