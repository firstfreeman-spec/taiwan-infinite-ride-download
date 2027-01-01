using UnrealBuildTool;
public class RideCheckTarget : TargetRules {
    public RideCheckTarget(TargetInfo target) : base(target) {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        ExtraModuleNames.Add("RideCheck");
    }
}
