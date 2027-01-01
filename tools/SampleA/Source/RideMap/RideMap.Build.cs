using UnrealBuildTool;
public class RideMap : ModuleRules {
    public RideMap(ReadOnlyTargetRules target) : base(target) {
        PCHUsage = PCHUsageMode.NoPCHs;
        PrivateDependencyModuleNames.AddRange(new string[]{"Core","CoreUObject","Engine","UnrealEd","Landscape","Foliage","PhysicsCore","ProceduralMeshComponent","RenderCore","RHI","MaterialEditor"});
    }
}
