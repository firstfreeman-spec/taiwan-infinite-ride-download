using UnrealBuildTool;

public class TaiwanInfiniteRide : ModuleRules
{
	public TaiwanInfiniteRide(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine", "InputCore" });
		PrivateDependencyModuleNames.AddRange(new[] { "Json", "RHI", "RenderCore", "Slate", "SlateCore", "D3D12RHI", "AudioMixer", "PakFile", "CinematicCamera", "LensComponent", "CameraCalibrationCore", "EngineCameras", "CelestialVault", "DaySequence", "Landscape" });
		AddEngineThirdPartyPrivateStaticDependencies(Target, "DX11", "DX12");
	}
}
