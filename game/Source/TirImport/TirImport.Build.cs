using UnrealBuildTool;

public class TirImport : ModuleRules
{
	public TirImport(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
		PrivateDependencyModuleNames.AddRange(new[] { "UnrealEd", "Landscape", "Foliage", "Json", "MeshDescription", "StaticMeshDescription",
			"MaterialEditor", "ImageCore", "RenderCore", "PhysicsCore", "PhysicsUtilities", "AssetTools", "Chaos", "Water", "WaterEditor" });
	}
}
