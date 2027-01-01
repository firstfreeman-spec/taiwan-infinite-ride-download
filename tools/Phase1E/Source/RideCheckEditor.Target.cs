using UnrealBuildTool;
public class RideCheckEditorTarget : TargetRules {
    public RideCheckEditorTarget(TargetInfo target) : base(target) {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        ExtraModuleNames.Add("RideCheck");
    }
}
