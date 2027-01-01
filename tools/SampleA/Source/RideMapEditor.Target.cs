using UnrealBuildTool;
public class RideMapEditorTarget : TargetRules {
    public RideMapEditorTarget(TargetInfo target) : base(target) {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        ExtraModuleNames.Add("RideMap");
    }
}
