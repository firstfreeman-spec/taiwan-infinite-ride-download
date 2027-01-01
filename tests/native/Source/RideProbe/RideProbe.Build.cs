using UnrealBuildTool;
public class RideProbe : ModuleRules {
    public RideProbe(ReadOnlyTargetRules target) : base(target) {
        PCHUsage = PCHUsageMode.NoPCHs;
        PrivateDependencyModuleNames.AddRange(new string[]{"Core","CoreUObject","Engine"});
    }
}
