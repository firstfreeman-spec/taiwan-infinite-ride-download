using UnrealBuildTool;

public class TaiwanInfiniteRideEditorTarget : TargetRules
{
	public TaiwanInfiniteRideEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.AddRange(new[] { "TaiwanInfiniteRide", "TirImport" });
	}
}
