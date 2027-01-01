using UnrealBuildTool;

public class TaiwanInfiniteRideTarget : TargetRules
{
	public TaiwanInfiniteRideTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.AddRange(new[] { "TaiwanInfiniteRide" });
	}
}
