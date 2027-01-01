using UnrealBuildTool;
public class RideProbeEditorTarget : TargetRules {
    public RideProbeEditorTarget(TargetInfo target) : base(target) {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        ExtraModuleNames.Add("RideProbe");
    }
}
