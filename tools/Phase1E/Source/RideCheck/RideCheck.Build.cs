using UnrealBuildTool;
public class RideCheck : ModuleRules {
    public RideCheck(ReadOnlyTargetRules target) : base(target) {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new string[] {"Core","CoreUObject","Engine","ProceduralMeshComponent"});
    }
}
