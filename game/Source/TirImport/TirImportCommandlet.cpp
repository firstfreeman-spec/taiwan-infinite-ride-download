#include "TirImportCommandlet.h"

#include "Animation/AnimSequence.h"
#include "Algo/Find.h"
#include "AssetCompilingManager.h"
#include "AssetImportTask.h"
#include "AssetToolsModule.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/SkyAtmosphereComponent.h"
#include "Components/SkyLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/VolumetricCloudComponent.h"
#include "Dom/JsonObject.h"
#include "Editor.h"
#include "Engine/DataTable.h"
#include "Engine/DirectionalLight.h"
#include "Engine/SkyLight.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/StaticMesh.h"
#include "Factories/FbxAnimSequenceImportData.h"
#include "Factories/FbxFactory.h"
#include "Factories/FbxImportUI.h"
#include "Factories/FbxSkeletalMeshImportData.h"
#include "HAL/IConsoleManager.h"
#include "Engine/PrimaryAssetLabel.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/Texture2D.h"
#include "FileHelpers.h"
#include "ImageUtils.h"
#include "Landscape.h"
#include "LandscapeComponent.h"
#include "LandscapeEdit.h"
#include "LandscapeGrassType.h"
#include "LandscapeInfo.h"
#include "LandscapeLayerInfoObject.h"
#include "MaterialEditingLibrary.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionConstant.h"
#include "Materials/MaterialExpressionConstant3Vector.h"
#include "Materials/MaterialExpressionCustom.h"
#include "Materials/MaterialExpressionLandscapeGrassOutput.h"
#include "Materials/MaterialExpressionLandscapeLayerSample.h"
#include "Materials/MaterialExpressionLandscapeVisibilityMask.h"
#include "Materials/MaterialExpressionLocalPosition.h"
#include "Materials/MaterialExpressionPerInstanceRandom.h"
#include "Materials/MaterialExpressionPreSkinnedPosition.h"
#include "Materials/MaterialExpressionTextureCoordinate.h"
#include "Materials/MaterialExpressionTime.h"
#include "Materials/MaterialExpressionTextureObjectParameter.h"
#include "Materials/MaterialExpressionTextureSampleParameter2D.h"
#include "Materials/MaterialExpressionSceneTexture.h"
#include "Materials/MaterialExpressionScalarParameter.h"
#include "Materials/MaterialExpressionSkyAtmosphereLightIlluminance.h"
#include "Materials/MaterialExpressionTransform.h"
#include "Materials/MaterialExpressionVectorParameter.h"
#include "Materials/MaterialExpressionVertexNormalWS.h"
#include "Materials/MaterialExpressionWorldPosition.h"
#include "Materials/MaterialInstanceConstant.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "PhysicsAssetUtils.h"
#include "PhysicsEngine/BodySetup.h"
#include "PhysicsEngine/PhysicsAsset.h"
#include "PhysicsEngine/PhysicsConstraintTemplate.h"
#include "PhysicsEngine/SkeletalBodySetup.h"
#include "Serialization/JsonSerializer.h"
#include "ShaderCompiler.h"
#include "StaticMeshAttributes.h"
#include "StaticMeshResources.h"
#include "ActorFactories/ActorFactory.h"
#include "Audio.h"
#include "Materials/MaterialExpressionFunctionInput.h"
#include "Materials/MaterialExpressionMaterialFunctionCall.h"
#include "Materials/MaterialExpressionEyeAdaptationInverse.h"
#include "Materials/MaterialExpressionLocalPosition.h"
#include "WaterBodyOceanActor.h"
#include "WaterBodyOceanComponent.h"
#include "WaterMeshComponent.h"
#include "WaterSplineComponent.h"
#include "WaterZoneActor.h"
#include "Sound/SoundWave.h"
#include "HAL/FileManager.h"
#include "UObject/SavePackage.h"

DEFINE_LOG_CATEGORY_STATIC(LogTirImport, Log, All);

namespace TirImport
{
constexpr int32 N = 1009;
const TCHAR* Root = TEXT("/Game/Map");  // 更新包用另一個名稱，才能和舊版同時存在

void Need(bool bOk, const FString& Why)
{
	if (!bOk)
	{
		UE_LOG(LogTirImport, Fatal, TEXT("%s"), *Why);
	}
}

TSharedPtr<FJsonObject> ReadJson(const FString& Path)
{
	FString Text;
	TSharedPtr<FJsonObject> Out;
	Need(FFileHelper::LoadFileToString(Text, *Path) && FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Out) && Out, Path);
	return Out;
}

int32 Whole(const TSharedPtr<FJsonObject>& Item, const TCHAR* Key)
{
	return int32(Item->GetNumberField(Key));
}

template <typename T>
T* Make(const FString& Name)
{
	UPackage* Package = CreatePackage(*(FString(Root) / Name));
	T* Object = NewObject<T>(Package, *FPaths::GetCleanFilename(Name), RF_Public | RF_Standalone);
	FAssetRegistryModule::AssetCreated(Object);
	return Object;
}

void Save(UObject* Object)
{
	UPackage* Package = Object->GetPackage();
	Package->MarkPackageDirty();
	FSavePackageArgs Args;
	Args.TopLevelFlags = RF_Public | RF_Standalone;
	const FString File = FPackageName::LongPackageNameToFilename(Package->GetName(), FPackageName::GetAssetPackageExtension());
	Need(UPackage::SavePackage(Package, Object, *File, Args), TEXT("無法存檔 ") + File);
}

/** 只支援專案自己產生的 GLB：單一節點、uint16 索引。 */
struct FGlb
{
	TSharedPtr<FJsonObject> Doc;
	TArray<uint8> Bytes;
	int64 Start = 0;

	explicit FGlb(const FString& Path)
	{
		Need(FFileHelper::LoadFileToArray(Bytes, *Path) && Bytes.Num() > 28, Path);
		uint32 Size = 0;
		FMemory::Memcpy(&Size, Bytes.GetData() + 12, 4);
		const FUTF8ToTCHAR Text(reinterpret_cast<const ANSICHAR*>(Bytes.GetData() + 20), Size);
		const FString Body(FStringView(Text.Get(), Text.Length()));
		Need(FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Body), Doc) && Doc, Path);
		Start = 28 + int64(Size);
	}

	TSharedPtr<FJsonObject> Entry(const TCHAR* List, int32 Index) const
	{
		return Doc->GetArrayField(List)[Index]->AsObject();
	}

	const uint8* View(int32 Index, int32* Count = nullptr) const
	{
		const TSharedPtr<FJsonObject> Item = Entry(TEXT("bufferViews"), Index);
		double Offset = 0;
		Item->TryGetNumberField(TEXT("byteOffset"), Offset);
		if (Count)
		{
			*Count = Whole(Item, TEXT("byteLength"));
		}
		return Bytes.GetData() + Start + int64(Offset);
	}

	template <typename T>
	TArray<T> Read(int32 Index, int32 Component) const
	{
		const TSharedPtr<FJsonObject> Item = Entry(TEXT("accessors"), Index);
		Need(Whole(Item, TEXT("componentType")) == Component && !Item->HasField(TEXT("byteOffset")), TEXT("GLB 格式不支援"));
		TArray<T> Out;
		Out.SetNumUninitialized(Whole(Item, TEXT("count")));
		FMemory::Memcpy(Out.GetData(), View(Whole(Item, TEXT("bufferView"))), int64(Out.Num()) * sizeof(T));
		return Out;
	}
};

struct FImporter
{
	FString Dir;
	TArray<FString> Only;  // 更新包只做這幾格
	int32 Chunk = 0;       // 更新包的編號，0 是完整的遊戲
	UMaterial* Solid = nullptr;
	UMaterial* Verge = nullptr;
	UMaterial* Textured = nullptr;
	UMaterial* Masked = nullptr;
	UMaterial* Ground = nullptr;
	UMaterial* Holed = nullptr;
	UMaterial* Far = nullptr;
	UMaterial* Grass = nullptr;
	UMaterial* Rice = nullptr;
	UMaterial* Ripe = nullptr;
	UMaterial* Weathered = nullptr;
	UMaterial* Shell = nullptr;
	UMaterial* Glow = nullptr;
	UMaterial* Asphalt = nullptr;
	UMaterial* Mirror = nullptr;
	TMap<FString, ULandscapeGrassType*> Growth;
	TMap<FString, ULandscapeLayerInfoObject*> Layers;
	TMap<FString, UMaterialInterface*> Materials;
	TMap<uint32, UTexture2D*> Textures;
	TMap<FString, UTexture2D*> Pictures;
	TMap<FString, UStaticMesh*> Meshes;

	template <typename T>
	T* Node(UMaterial* Material)
	{
		return CastChecked<T>(UMaterialEditingLibrary::CreateMaterialExpression(Material, T::StaticClass()));
	}

	/** Roughness 為 0 時，粗糙度由材質自己算。 */
	void Complete(UMaterial* Material, float Roughness, float Specular = 0.2f)
	{
		if (Roughness > 0)
		{
			auto* Rough = Node<UMaterialExpressionScalarParameter>(Material);
			Rough->ParameterName = TEXT("Rough");
			Rough->DefaultValue = Roughness;
			UMaterialEditingLibrary::ConnectMaterialProperty(Rough, TEXT(""), MP_Roughness);
		}
		auto* Shine = Node<UMaterialExpressionConstant>(Material);
		Shine->R = Specular;
		UMaterialEditingLibrary::ConnectMaterialProperty(Shine, TEXT(""), MP_Specular);
		Material->SetUsageByFlag(MATUSAGE_InstancedStaticMeshes, true);
		Material->PostEditChange();
		Save(Material);
	}

	void MakeMaterials()
	{
		Solid = Make<UMaterial>(TEXT("Material/M_Solid"));
		Solid->TwoSided = true;
		auto* Color = Node<UMaterialExpressionVectorParameter>(Solid);
		Color->ParameterName = TEXT("Color");
		UMaterialEditingLibrary::ConnectMaterialProperty(Color, TEXT(""), MP_BaseColor);
		Complete(Solid, 0.85f);
		// 路面的側邊高出草地幾公分。用柏油的黑色或側面的明暗都會像一條黑線，所以用路肩的泥土色，並且和地面一樣朝上受光
		Verge = Make<UMaterial>(TEXT("Material/M_RoadSide"));
		Verge->TwoSided = true;
		Verge->bTangentSpaceNormal = false;
		UMaterialEditingLibrary::ConnectMaterialProperty(Code(Verge, CMOT_Float3, {}, TEXT("return float3(0.20, 0.18, 0.105);")), TEXT(""), MP_BaseColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Code(Verge, CMOT_Float3, {}, TEXT("return float3(0, 0, Parameters.TwoSidedSign);")), TEXT(""), MP_Normal);
		Complete(Verge, 0.9f);
		for (bool bMask : {false, true})
		{
			UMaterial* Material = Make<UMaterial>(bMask ? TEXT("Material/M_Masked") : TEXT("Material/M_Textured"));
			Material->TwoSided = true;
			Material->BlendMode = bMask ? BLEND_Masked : BLEND_Opaque;
			auto* Texture = Node<UMaterialExpressionTextureSampleParameter2D>(Material);
			Texture->ParameterName = TEXT("Color");
			if (bMask)
			{
				Material->SetShadingModel(MSM_TwoSidedFoliage);  // 葉片會透光
				// 光在樹冠裡穿過好幾層葉子，每層都再染一次綠，直接用葉色會綠得像塑膠，所以透光的顏色較淡
				auto* Through = Code(Material, CMOT_Float3, {{TEXT("Color"), Texture}}, TEXT("return 0.75 * lerp(dot(Color.rgb, float3(0.3, 0.6, 0.1)).xxx, Color.rgb, 0.62);"));
				UMaterialEditingLibrary::ConnectMaterialProperty(Through, TEXT(""), MP_SubsurfaceColor);
			}
			Texture->Texture = LoadObject<UTexture>(nullptr, TEXT("/Engine/EngineResources/DefaultTexture.DefaultTexture"));
			auto* Tint = Node<UMaterialExpressionVectorParameter>(Material);
			Tint->ParameterName = TEXT("Tint");
			Tint->DefaultValue = FLinearColor::White;
			auto* Bump = Node<UMaterialExpressionTextureSampleParameter2D>(Material);  // 樹幹與葉片的凹凸，沒有的話是平的
			Bump->ParameterName = TEXT("Bump");
			Bump->SamplerType = SAMPLERTYPE_Normal;
			Bump->Texture = LoadObject<UTexture>(nullptr, TEXT("/Engine/EngineMaterials/FlatNormal.FlatNormal"));
			UMaterialEditingLibrary::ConnectMaterialProperty(Bump, TEXT("RGB"), MP_Normal);
			auto* Mixed = Code(Material, CMOT_Float3, {{TEXT("Color"), Texture}, {TEXT("Tint"), Tint}}, bMask ? TEXT("return lerp(dot(Color.rgb, float3(0.3, 0.6, 0.1)).xxx, Color.rgb, 0.8) * Tint.rgb;") : TEXT("return Color.rgb * Tint.rgb;"));
			UMaterialEditingLibrary::ConnectMaterialProperty(Mixed, TEXT(""), MP_BaseColor);
			if (bMask)
			{
				UMaterialEditingLibrary::ConnectMaterialProperty(Texture, TEXT("A"), MP_OpacityMask);
				auto* Tall = Code(Material, CMOT_Float1, {{TEXT("Local"), Node<UMaterialExpressionPreSkinnedPosition>(Material)}}, TEXT("float z = max(Local.z, 0); return 1.3 * z / (z + 250);"));  // 越高擺動越大，一公尺多的灌木也看得出微風
				auto* Sway = Blow(Material, Tall, 1, 0.7f);
				UMaterialEditingLibrary::ConnectMaterialProperty(Sway, TEXT(""), MP_WorldPositionOffset);
			}
			Complete(Material, 0.85f);
			(bMask ? Masked : Textured) = Material;
		}
		Grass = MakeBlades(TEXT("Material/M_Grass"), FLinearColor(0.045f, 0.085f, 0.020f), FLinearColor(0.150f, 0.215f, 0.050f), 0.35f, 1);
		Rice = MakeBlades(TEXT("Material/M_Rice"), FLinearColor(0.040f, 0.095f, 0.016f), FLinearColor(0.135f, 0.270f, 0.040f), -0.45f, 0.6f);
		Ripe = MakeBlades(TEXT("Material/M_Rice_Ripe"), FLinearColor(0.110f, 0.130f, 0.030f), FLinearColor(0.420f, 0.330f, 0.085f), 0.35f, 0.5f);
		// 車燈：自己發光，亮度跟著曝光走，白天與黃昏看起來一樣亮
		Glow = Make<UMaterial>(TEXT("Material/M_Glow"));
		Glow->SetShadingModel(MSM_Unlit);
		auto* Lamp = Node<UMaterialExpressionVectorParameter>(Glow);
		Lamp->ParameterName = TEXT("Color");
		auto* Lit = Code(Glow, CMOT_Float3, {{TEXT("Color"), Lamp}, {TEXT("Bright"), Node<UMaterialExpressionEyeAdaptationInverse>(Glow)}}, TEXT("return Color.rgb * Bright * 5;"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Lit, TEXT(""), MP_EmissiveColor);
		Glow->SetUsageByFlag(MATUSAGE_InstancedStaticMeshes, true);  // 路燈是大量擺放的
		Glow->PostEditChange();
		Save(Glow);
		// 陽光的明暗，日落時由遊戲把 Part 調到 0，見 FTirLook::Sunset
		UMaterial* Fade = Make<UMaterial>(TEXT("Material/M_SunFade"));
		Fade->MaterialDomain = MD_LightFunction;
		auto* Part = Node<UMaterialExpressionScalarParameter>(Fade);
		Part->ParameterName = TEXT("Part");
		Part->DefaultValue = 1;
		UMaterialEditingLibrary::ConnectMaterialProperty(Part, TEXT(""), MP_EmissiveColor);
		Fade->PostEditChange();
		Save(Fade);
		// 燈箱招牌：同樣自己發光，另外保留文字。遊戲以名稱載入，天黑時換上
		UMaterial* Board = Make<UMaterial>(TEXT("Material/M_GlowSign"));
		Board->SetShadingModel(MSM_Unlit);
		auto* Words = Node<UMaterialExpressionTextureSampleParameter2D>(Board);
		Words->ParameterName = TEXT("Words");
		Words->Texture = Photo(TEXT("signs"));
		auto* Power = Node<UMaterialExpressionVectorParameter>(Board);
		Power->ParameterName = TEXT("Color");
		auto* Shine = Code(Board, CMOT_Float3, {{TEXT("Words"), Words}, {TEXT("Color"), Power}, {TEXT("Bright"), Node<UMaterialExpressionEyeAdaptationInverse>(Board)}}, TEXT("return Words.rgb * Color.rgb * Bright * 5;"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Shine, TEXT(""), MP_EmissiveColor);
		Board->PostEditChange();
		Save(Board);
		MakeAsphalt();
		MakeWeathered();
		MakeShell();
		MakeMirror();
		MakeLens();
		Far = MakeGround(TEXT("Material/M_FarGround"), false, false);
	}

	/** 引擎內建的 SimpleGrassWind。Weight 為各點擺動的比例。 */
	UMaterialExpression* Blow(UMaterial* Material, UMaterialExpression* Weight, float Strength, float Speed)
	{
		auto* Call = Node<UMaterialExpressionMaterialFunctionCall>(Material);
		Need(Call->SetMaterialFunction(LoadObject<UMaterialFunctionInterface>(nullptr, TEXT("/Engine/Functions/Engine_MaterialFunctions01/WorldPositionOffset/SimpleGrassWind.SimpleGrassWind"))), TEXT("引擎沒有 SimpleGrassWind"));
		int32 Found = 0;
		for (FFunctionExpressionInput& Input : Call->FunctionInputs)
		{
			const FString Name = Input.ExpressionInput->InputName.ToString();
			if (Name == TEXT("WindWeight"))
			{
				Input.Input.Connect(0, Weight);
				Found++;
			}
			else if (Name == TEXT("WindIntensity") || Name == TEXT("WindSpeed"))
			{
				auto* Value = Node<UMaterialExpressionConstant>(Material);
				Value->R = Name == TEXT("WindSpeed") ? Speed : Strength;
				Input.Input.Connect(0, Value);
				Found++;
			}
			else
			{
				Input.Input.Connect(0, Node<UMaterialExpressionConstant3Vector>(Material));
			}
		}
		Need(Found == 3, TEXT("SimpleGrassWind 的輸入名稱不同"));
		return Call;
	}

	/** 草葉：實體葉片，越靠近葉尖擺動越大。 */
	UMaterial* MakeBlades(const TCHAR* Name, const FLinearColor& Foot, const FLinearColor& Tip, float Dry, float Wind)
	{
		UMaterial* Blades = Make<UMaterial>(Name);
		Blades->TwoSided = true;
		Blades->bTangentSpaceNormal = false;
		Blades->SetShadingModel(MSM_TwoSidedFoliage);
		auto* Uv = Node<UMaterialExpressionTextureCoordinate>(Blades);
		auto* Random = Node<UMaterialExpressionPerInstanceRandom>(Blades);
		auto Constant = [&](const FLinearColor& Value)
		{
			auto* Out = Node<UMaterialExpressionConstant3Vector>(Blades);
			Out->Constant = Value;
			return Out;
		};
		auto Number = [&](float Value)
		{
			auto* Out = Node<UMaterialExpressionConstant>(Blades);
			Out->R = Value;
			return Out;
		};
		auto* Tone = Code(Blades, CMOT_Float3, {{TEXT("Uv"), Uv}, {TEXT("Rnd"), Random}, {TEXT("Foot"), Constant(Foot)}, {TEXT("Tip"), Constant(Tip)}, {TEXT("Dry"), Number(Dry)}}, TEXT(R"(
float3 c = lerp(Foot, Tip, Uv.y);
c = lerp(c, float3(0.260, 0.225, 0.090) * (0.35 + 0.65 * Uv.y), saturate(Uv.x * 1.6 - 1.5 + Dry + 0.35 * Rnd));
return c * (0.8 + 0.4 * Rnd);
)"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Tone, TEXT(""), MP_BaseColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Tone, TEXT(""), MP_SubsurfaceColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Node<UMaterialExpressionVertexNormalWS>(Blades), TEXT(""), MP_Normal);
		auto* Bend = Code(Blades, CMOT_Float1, {{TEXT("Uv"), Uv}}, TEXT("return Uv.y * Uv.y;"));  // 越靠近葉尖擺動越大
		auto* Sway = Blow(Blades, Bend, Wind, 1);
		UMaterialEditingLibrary::ConnectMaterialProperty(Sway, TEXT(""), MP_WorldPositionOffset);
		Complete(Blades, 0.75f);
		return Blades;
	}

	UMaterialExpressionCustom* Code(UMaterial* Material, ECustomMaterialOutputType Type, const TArray<TPair<const TCHAR*, UMaterialExpression*>>& Inputs, const TCHAR* Text)
	{
		auto* Out = Node<UMaterialExpressionCustom>(Material);
		Out->OutputType = Type;
		Out->Inputs.SetNum(Inputs.Num());
		for (int32 K = 0; K < Inputs.Num(); K++)
		{
			Out->Inputs[K].InputName = Inputs[K].Key;
			Out->Inputs[K].Input.Connect(0, Inputs[K].Value);
		}
		// 世界座標以 10,240 m 循環，單位公尺。引擎的 WSFmodDemote 在離原點數百公里處不準，貼圖會拉成條紋，
		// 所以先取鏡頭位置的餘數，再加上離鏡頭的距離
		Out->Code = FString(Text).Replace(TEXT("TIR_PLACE"), TEXT(R"(float3 place = GetTranslatedWorldPosition(Parameters) - ResolvedView.PreViewTranslationLow - fmod(ResolvedView.PreViewTranslationHigh, 1024000.0);
place = (place - floor(place / 1024000.0) * 1024000.0) * 0.01;)"));
		return Out;
	}

	/** 下載的貼圖，由 assets.py 放進資料夾。 */
	UTexture2D* Photo(const TCHAR* Name)
	{
		const bool bNormal = FString(Name).EndsWith(TEXT("_normal"));
		UTexture2D*& Texture = Pictures.FindOrAdd(Name);
		if (!Texture)
		{
			FImage Decoded;
			Need(FImageUtils::LoadImage(*(Dir / TEXT("texture") / Name + TEXT(".jpg")), Decoded), FString(TEXT("貼圖無法讀取 ")) + Name);
			Texture = Make<UTexture2D>(FString(TEXT("Texture/P_")) + Name);
			if (bNormal)
			{
				Decoded.GammaSpace = EGammaSpace::Linear;  // 圖檔預設當成 sRGB，直接轉換會把 0.5 變成 0.21，凹凸全歪向一邊
			}
			Decoded.ChangeFormat(ERawImageFormat::BGRA8, bNormal ? EGammaSpace::Linear : EGammaSpace::sRGB);
			Texture->Source.Init(Decoded);
			Texture->SRGB = !bNormal;  // 粗糙度也照一般圖片存，材質裡只用它和平均值的比
			Texture->CompressionSettings = bNormal ? TC_Normalmap : TC_Default;
			Texture->PostEditChange();
			Save(Texture);
		}
		return Texture;
	}

	UMaterialExpressionTextureObjectParameter* Picture(UMaterial* Material, const TCHAR* Name)
	{
		const bool bNormal = FString(Name).EndsWith(TEXT("_normal"));
		auto* Out = Node<UMaterialExpressionTextureObjectParameter>(Material);
		Out->ParameterName = Name;
		Out->Texture = Photo(Name);
		Out->SamplerType = bNormal ? SAMPLERTYPE_Normal : SAMPLERTYPE_Color;
		return Out;
	}

	void MakeAsphalt()
	{
		Asphalt = Make<UMaterial>(TEXT("Material/M_Asphalt"));
		Asphalt->TwoSided = true;
		Asphalt->bTangentSpaceNormal = false;
		auto* Paint = Node<UMaterialExpressionVectorParameter>(Asphalt);  // 標線的顏色，Cover 為 1 時才用
		Paint->ParameterName = TEXT("Paint");
		auto* Cover = Node<UMaterialExpressionScalarParameter>(Asphalt);
		Cover->ParameterName = TEXT("Cover");
		auto* Shade = Code(Asphalt, CMOT_Float3, {{TEXT("Up"), Node<UMaterialExpressionVertexNormalWS>(Asphalt)}, {TEXT("Tar"), Picture(Asphalt, TEXT("road_color"))}, {TEXT("TarN"), Picture(Asphalt, TEXT("road_normal"))}, {TEXT("TarR"), Picture(Asphalt, TEXT("road_rough"))}, {TEXT("Old"), Picture(Asphalt, TEXT("asphalt_color"))}, {TEXT("Uv"), Node<UMaterialExpressionTextureCoordinate>(Asphalt)}, {TEXT("Paint"), Paint}, {TEXT("Cover"), Cover}}, TEXT(R"(
TIR_PLACE
float2 p = place.xy;
float away = length(GetTranslatedWorldPosition(Parameters) - ResolvedView.TranslatedWorldCameraOrigin) * 0.01;
// 兩種大小、轉不同方向的石粒混合，看不出每 2 公尺重複一次
float2 q = p / 2;
float2 r = float2(p.x * 0.8 - p.y * 0.6, p.x * 0.6 + p.y * 0.8) / 3.1;
const float3 grey = 0.333;
float mean = dot(Texture2DSampleLevel(Tar, TarSampler, 0.5, 12).rgb, grey);
// 石粒騎起來會被動態模糊抹掉，路面的變化要靠幾十公分到幾公尺的深淺
float even = dot(Texture2DSampleLevel(Old, OldSampler, 0.5, 12).rgb, grey);
float cloud = dot(Texture2DSampleLevel(Old, OldSampler, p.yx / 43, 3).rgb, grey) / even;
float spot = dot(Texture2DSampleBias(Old, OldSampler, float2(p.x * 0.6 + p.y * 0.8, p.y * 0.6 - p.x * 0.8) / 11, 1).rgb, grey) / even;
float2 along = Cover < 0.5 ? float2(Uv.x / 3.4, Uv.y / 14) : p.yx / 4.3;  // 路面的裂縫順著行駛方向拉長
float crack = dot(Texture2DSample(Old, OldSampler, along).rgb, grey) / even;
float blend = smoothstep(0.85, 1.15, dot(Texture2DSampleLevel(Tar, TarSampler, p / 23, 5).rgb, grey) / mean);
float stone = lerp(dot(Texture2DSample(Tar, TarSampler, q).rgb, grey), dot(Texture2DSample(Tar, TarSampler, r).rgb, grey), blend) / mean;
float2 a = UnpackNormalMap(Texture2DSample(TarN, TarNSampler, q)).xy;
float2 b = UnpackNormalMap(Texture2DSample(TarN, TarNSampler, r)).xy;
a.y = -a.y;
b = b.x * float2(0.8, -0.6) - b.y * float2(0.6, 0.8);  // 轉回世界方向
float2 bump = lerp(a, b, blend);
Normal = normalize(Up + float3(bump, 0) * 1.7 * saturate(1.3 - away / 90));
// 補過的瀝青較深較亮，露出石粒的地方較淺較粗
float worn = smoothstep(0.55, 1.45, 0.5 * cloud + 0.5 * spot);
float dull = lerp(Texture2DSample(TarR, TarRSampler, q).r, Texture2DSample(TarR, TarRSampler, r).r, blend) - Texture2DSampleLevel(TarR, TarRSampler, 0.5, 12).r;
Rough = saturate(lerp(0.66, 0.92, worn) + 3 * dull);
// 曬了多年的柏油是中灰色。0.125 對照負責人的行車影片，新鋪的才會接近 0.06
float3 tone = 0.125 * pow(max(stone, 0.05), 0.8) * lerp(0.62, 1.38, worn) * lerp(0.45, 1, smoothstep(0.35, 0.85, crack)) * float3(0.98, 1, 1.01);
#define RND(a, b) frac(sin(dot(float2(a, b), float2(12.9898, 78.233))) * 43758.5453)
float grit = dot(Texture2DSample(Old, OldSampler, p / 1.7).rgb, grey) / even;
if (Cover < 0.5)
{
	// Uv.x 為離中線的公尺數（岔路依路寬換算），Uv.y 為沿路的公尺數
	float u = Uv.x, s = Uv.y, side = abs(u);
	// 輪胎常壓的兩條較平較深，車道中央滴過油，路邊積砂
	float track = exp(-pow((side - 1.05) / 0.28, 2)) + exp(-pow((side - 2.5) / 0.28, 2));
	tone *= 1 - 0.20 * track * saturate(0.4 + 0.6 * cloud);
	Rough = saturate(Rough - 0.10 * track);
	tone *= 1 - 0.28 * exp(-pow((side - 1.75) / 0.22, 2)) * smoothstep(0.7, 1.4, spot);
	// 磨白的刮痕：細長、斷斷續續，順著行駛方向
	float scuff = 0;
	for (int j = 0; j < 2; j++)
	{
		float part = s / 23 + j * 0.41, block = floor(part), q = frac(part);
		float mid = lerp(-3.0, 3.0, RND(block, 81.3 + j)) + 0.05 * sin(s * 0.7 + j);
		float reach = smoothstep(0, 0.2, q) * smoothstep(0, 0.3, 0.3 + 0.7 * RND(block, 87.1 + j) - q) * step(RND(block, 93.7 + j), 0.5);
		scuff += reach * exp(-pow((u - mid) / 0.05, 2));
	}
	tone *= 1 + 0.5 * saturate(scuff) * smoothstep(0.9, 1.25, grit) * saturate(1.5 - away / 45);
	float dust = smoothstep(2.75, 3.5, side + 0.35 * (grit - 1)) * smoothstep(0.6, 1.2, cloud);
	tone = lerp(tone, float3(0.190, 0.168, 0.135) * (0.6 + 0.4 * grit), 0.55 * dust);
	// 挖過再補的方塊：每 17 公尺最多一塊，邊緣有深色的瀝青縫
	float cell = floor(s / 17), v = s - cell * 17;
	if (RND(cell, 3.1) < 0.42)
	{
		float2 low = float2(lerp(-3.1, 1.4, RND(cell, 1.7)), lerp(0.5, 9, RND(cell, 5.3)));
		float2 size = float2(lerp(0.7, 2.1, RND(cell, 7.9)), lerp(1.0, 6.5, RND(cell, 9.1)));
		float2 d = min(float2(u, v) - low, low + size - float2(u, v)) + 0.03 * (grit - 1);
		float inside = min(d.x, d.y);
		tone *= lerp(1, RND(cell, 11.3) < 0.6 ? 0.58 : 1.30, smoothstep(0, 0.02, inside));
		tone *= 1 - 0.65 * exp(-pow(inside / 0.025, 2)) * saturate(1.6 - away / 40);
	}
	// 埋管線留下的長條，連續幾十公尺
	float run = floor(s / 140), start = lerp(5, 50, RND(run, 21.3)), t = s - run * 140;
	if (RND(run, 17.7) < 0.5 && t > start && t < start + lerp(25, 80, RND(run, 23.9)))
	{
		float d = 0.32 - abs(u - lerp(-2.6, 2.6, RND(run, 19.1))) + 0.02 * (grit - 1);
		tone *= lerp(1, 0.62, smoothstep(0, 0.02, d));
		tone *= 1 - 0.6 * exp(-pow(d / 0.02, 2)) * saturate(1.6 - away / 40);
	}
	// 裂縫以平行行駛方向為主：輪跡兩側的縱向長裂縫，老舊處再加上順路拉長的龜裂
	float fresh = saturate(1.6 - away / 40);
	if (fresh > 0)
	{
		float wander = 0.10 * sin(s * 0.9 + 2 * sin(s * 0.23)) + 0.035 * sin(s * 4.1 + 1.7 * sin(s * 1.3)) + 0.02 * (grit - 1);
		for (int i = 0; i < 4; i++)
		{
			float part = s / 31 + i * 0.27, block = floor(part), q = frac(part);
			float mid = lerp(-3.2, 3.2, RND(block, 31.7 + i)) + wander * (0.6 + 0.8 * RND(block, 41.3 + i));
			float reach = smoothstep(0, 0.12, q - 0.5 * RND(block, 51.1 + i)) * smoothstep(0, 0.12, 0.65 + 0.35 * RND(block, 61.9 + i) - q);
			float width = lerp(0.005, 0.016, saturate(cloud - 0.5)) * reach;
			tone *= 1 - 0.8 * fresh * step(RND(block, 71.3 + i), 0.75) * reach * (1 - smoothstep(width, width + 0.012, abs(u - mid)));
		}
		float old = smoothstep(1.02, 1.35, cloud) * saturate(0.25 + track);
		if (old > 0.01)
		{
			float2 g = float2(u * 5.5 + 0.5 * wander, s * 1.1), home = floor(g);
			float first = 9, second = 9;
			for (int a = -1; a <= 1; a++)
			{
				for (int b = -1; b <= 1; b++)
				{
					float2 c = home + float2(a, b);
					float d = length(c + 0.15 + 0.7 * float2(RND(c.x, c.y), RND(c.y, c.x + 5)) - g);
					second = min(second, max(first, d));
					first = min(first, d);
				}
			}
			tone *= 1 - 0.7 * old * fresh * (1 - smoothstep(0.03, 0.10, second - first));
		}
	}
	return tone;
}
// 標線：漆面被磨掉的地方露出柏油。先大片褪色，再沿石粒與裂縫剝落
float fade = smoothstep(0.75, 1.5, 0.45 * cloud + 0.55 * spot);
float chip = 0.55 * grit + 0.45 * stone;
float hold = smoothstep(0.42 + 0.50 * fade, 0.62 + 0.50 * fade, chip + 0.12);
hold *= smoothstep(0.30, 0.62, crack);
float2 cut = abs(frac(p * 1.3 + 0.25 * (float2(grit, stone) - 1)) - 0.5);
hold *= 1 - 0.8 * fade * (1 - smoothstep(0.006, 0.03, min(cut.x, cut.y)));
hold = lerp(hold, lerp(0.92, 0.62, fade), saturate(away / 70 - 0.35));  // 遠處改用平均值，才不會閃爍
Rough = lerp(Rough, 0.62, hold);
Normal = normalize(lerp(Normal, Up, 0.6 * hold));
return lerp(tone, Paint.rgb * lerp(0.92, 0.62, fade) * (0.82 + 0.18 * grit), 0.96 * hold);
)"));
		Shade->AdditionalOutputs.SetNum(2);
		Shade->AdditionalOutputs[0] = {TEXT("Normal"), CMOT_Float3};
		Shade->AdditionalOutputs[1] = {TEXT("Rough"), CMOT_Float1};
		Shade->RebuildOutputs();
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("return"), MP_BaseColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Normal"), MP_Normal);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Rough"), MP_Roughness);
		Complete(Asphalt, 0);
	}

	/** 後照鏡：貼上 OBS 送來的手機畫面，沒有時只映出天空的明暗，不畫車後方。畫面與方向由 TirRider 每格更新。 */
	void MakeMirror()
	{
		Mirror = Make<UMaterial>(TEXT("Material/M_Mirror"));
		Mirror->SetShadingModel(MSM_Unlit);
		Mirror->bTangentSpaceNormal = false;
		Mirror->bHasPixelAnimation = true;  // 鏡中景物會動，鏡面本身不動，不加會拖影
		auto Vector = [&](const TCHAR* Name)
		{
			auto* Out = Node<UMaterialExpressionVectorParameter>(Mirror);
			Out->ParameterName = Name;
			Out->DefaultValue = FLinearColor(1, 0, 0);
			return Out;
		};
		auto* Phone = Node<UMaterialExpressionTextureObjectParameter>(Mirror);
		Phone->ParameterName = TEXT("Phone");
		Phone->Texture = LoadObject<UTexture>(nullptr, TEXT("/Engine/EngineResources/DefaultTexture.DefaultTexture"));
		Phone->SamplerType = SAMPLERTYPE_Color;
		auto* Frame = Vector(TEXT("Frame"));
		Frame->DefaultValue = FLinearColor(0, 1, 1);
		auto* Shade = Code(Mirror, CMOT_Float3, {{TEXT("Up"), Node<UMaterialExpressionVertexNormalWS>(Mirror)},
			{TEXT("Phone"), Phone}, {TEXT("Place"), Node<UMaterialExpressionLocalPosition>(Mirror)}, {TEXT("Centre"), Vector(TEXT("Centre"))}, {TEXT("Outward"), Vector(TEXT("Outward"))}, {TEXT("Upward"), Vector(TEXT("Upward"))}, {TEXT("Frame"), Frame},
			{TEXT("Bright"), Node<UMaterialExpressionEyeAdaptationInverse>(Mirror)}, {TEXT("Sky"), Node<UMaterialExpressionSkyAtmosphereDistantLightScatteredLuminance>(Mirror)}}, TEXT(R"(
if (Frame.x > 0)
{
	// 手機畫面貼在鏡面上，寬度填滿，上下多的部分裁掉。Frame 是半寬、畫面寬高比，與是否左右相反
	float side = Place.y < 0 ? -1 : 1;
	float3 d = Place * float3(1, side, 1) - Centre;
	float2 at = float2(dot(d, Outward) * side * Frame.z, -dot(d, Upward) * Frame.y) / Frame.x;
	return Texture2DSampleBias(Phone, PhoneSampler, saturate(0.5 + 0.5 * at), 0).rgb * Bright;
}
float3 r = reflect(-Parameters.CameraVector, normalize(Up));
// 映出現在的天空亮度與顏色，白天是淡藍白，晚上自然變暗。最暗留一點銀灰
return Sky * lerp(0.45, 1.25, smoothstep(-0.25, 0.35, r.z)) + float3(0.020, 0.022, 0.024) * Bright;
)"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT(""), MP_EmissiveColor);
		Mirror->PostEditChange();
		Save(Mirror);
	}

	/** 鏡頭效果，參考負責人的行車影片：廣角鏡的桶狀彎曲、邊緣失焦，以及近處景物的動態模糊。
	    位移由深度與前一格的鏡頭算出，車頭與遠景不受動態模糊影響。 */
	void MakeLens()
	{
		UMaterial* Lens = Make<UMaterial>(TEXT("Material/M_Lens"));
		Lens->MaterialDomain = MD_PostProcess;
		Lens->BlendableLocation = BL_SceneColorAfterTonemapping;
		Lens->BlendablePriority = -10;  // 動態模糊要排在引擎的鏡頭彎曲之前，深度才對得上
		auto Scene = [&](ESceneTextureId Id)
		{
			auto* Out = Node<UMaterialExpressionSceneTexture>(Lens);
			Out->SceneTextureId = Id;
			return Out;
		};
		auto Number = [&](const TCHAR* Name, float Value)
		{
			auto* Out = Node<UMaterialExpressionScalarParameter>(Lens);
			Out->ParameterName = Name;
			Out->DefaultValue = Value;
			return Out;
		};
		auto* Shade = Code(Lens, CMOT_Float3, {{TEXT("Picture"), Scene(PPI_PostProcessInput0)}, {TEXT("Depth"), Scene(PPI_SceneDepth)}, {TEXT("Move"), Number(TEXT("Move"), 0.5f)}, {TEXT("Fade"), Number(TEXT("Fade"), 500)}, {TEXT("Sharp"), Number(TEXT("Sharp"), 1000)}, {TEXT("Bend"), Number(TEXT("Bend"), 0.4f)}, {TEXT("Soft"), Number(TEXT("Soft"), 0.004f)}, {TEXT("Curved"), Number(TEXT("Curved"), 0)}}, TEXT(R"(
#define TIR_COLOR(uv) SceneTextureLookup(ViewportUVToSceneTextureUV(uv, 14), 14, true).rgb
#define TIR_DEPTH(uv) SceneTextureLookup(ViewportUVToSceneTextureUV(uv, 1), 1, false).r
float wide = ResolvedView.ViewSizeAndInvSize.x * ResolvedView.ViewSizeAndInvSize.w;
float2 shape = float2(wide, 1) / length(float2(wide, 1));
float2 from = GetViewportUV(Parameters) * 2 - 1;
float r2 = dot(from * shape, from * shape);  // 中央 0，四角 1
// 越靠邊取樣越往外，直線向外鼓起。四角仍對到四角，不會露出黑邊
float2 at = 0.5 + 0.5 * from * (1 - Bend + Bend * r2);
float depth = TIR_DEPTH(at);
// 近處的路面與護欄掃過去才模糊，Fade 外漸漸清楚，Sharp 外完全清楚。車子本身在 1.5 m 內，保持清楚
float near = saturate((depth - 150) / 50) * (1 - saturate((depth - Fade) / max(Sharp - Fade, 1)));
float2 here = (at * 2 - 1) * float2(1, -1);
float4 past = mul(float4(here, ConvertToDeviceZ(depth), 1), ResolvedView.ClipToPrevClip);
float2 move = (here - past.xy / past.w) * float2(0.5, -0.5) * near;
// 換算成 30 fps 攝影機的快門，遊戲跑得再快，模糊的程度都一樣
move *= Move / 30 / max(ResolvedView.DeltaTime, 0.004);
move *= min(1, 0.03 / max(length(move), 1e-6));
// 彎曲交給引擎時，這裡還是彎曲前的畫面，先算出這一點最後會落在哪裡
float before = sqrt(r2);
float after = before;
for (int k = 0; k < 4; k++) after -= (after * (1 - Curved + Curved * after * after) - before) / (1 - Curved + 3 * Curved * after * after);
float soft = Soft * smoothstep(0.30, 1.0, after * after) * (1 - Curved + Curved * after * after);
float3 sum = TIR_COLOR(at);
if (soft < 0.0002 && length(move) < 0.0003) return sum;
float count = 1;
const int Taps = 14;
for (int i = 0; i < Taps; i++)
{
	float part = (i + 0.5) / Taps;
	float turn = i * 2.3999632;
	float2 uv = saturate(at + move * (part - 0.5) + soft * sqrt(part) * float2(cos(turn) / wide, sin(turn)));
	float use = lerp(1, saturate((TIR_DEPTH(uv) - 150) / 50), near);  // 不把車頭抹進路面
	sum += TIR_COLOR(uv) * use;
	count += use;
}
return sum / count;
)"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT(""), MP_EmissiveColor);
		Lens->PostEditChange();
		Save(Lens);
	}

	/** 混凝土、粉刷牆與鐵皮：同一個材質，依世界位置加上顆粒、水痕與板縫。Stripe 為鐵皮波浪的深淺。 */
	void MakeWeathered()
	{
		Weathered = Make<UMaterial>(TEXT("Material/M_Weathered"));
		Weathered->TwoSided = true;
		Weathered->bTangentSpaceNormal = false;
		auto* Color = Node<UMaterialExpressionVectorParameter>(Weathered);
		Color->ParameterName = TEXT("Color");
		auto* Stripe = Node<UMaterialExpressionScalarParameter>(Weathered);
		Stripe->ParameterName = TEXT("Stripe");
		auto* Grime = Node<UMaterialExpressionScalarParameter>(Weathered);
		Grime->ParameterName = TEXT("Grime");
		Grime->DefaultValue = 0.5f;
		auto* Size = Node<UMaterialExpressionScalarParameter>(Weathered);
		Size->ParameterName = TEXT("BumpSize");
		Size->DefaultValue = 2.7f;
		auto* Depth = Node<UMaterialExpressionScalarParameter>(Weathered);
		Depth->ParameterName = TEXT("BumpDepth");
		Depth->DefaultValue = 4;
		auto* Relief = Node<UMaterialExpressionScalarParameter>(Weathered);
		Relief->ParameterName = TEXT("Relief");
		Relief->DefaultValue = 1;
		auto* Bump = Picture(Weathered, TEXT("concrete_normal"));
		Bump->ParameterName = TEXT("Bump");
		auto* Shade = Code(Weathered, CMOT_Float3, {{TEXT("Up"), Node<UMaterialExpressionVertexNormalWS>(Weathered)}, {TEXT("Uv"), Node<UMaterialExpressionTextureCoordinate>(Weathered)}, {TEXT("Color"), Color}, {TEXT("Stripe"), Stripe}, {TEXT("Grime"), Grime}, {TEXT("Tar"), Picture(Weathered, TEXT("asphalt_color"))}, {TEXT("Bump"), Bump}, {TEXT("Size"), Size}, {TEXT("Depth"), Depth}, {TEXT("Relief"), Relief}, {TEXT("Coarse"), Picture(Weathered, TEXT("road_normal"))}}, TEXT(R"(
TIR_PLACE
float3 p = place;
float2 side = abs(Up.x) > abs(Up.y) ? p.yz : p.xz;
float level = saturate(abs(Up.z) * 3 - 1.2);
float2 q = lerp(side, p.xy, step(0.5, level));
// 取較模糊的層級，柏油貼圖的石粒與裂縫才不會出現在牆上
float grain = dot(Texture2DSampleBias(Tar, TarSampler, q / 1.1, 1.5).rgb, 0.333);
float cloud = dot(Texture2DSampleLevel(Tar, TarSampler, q.yx / 23, 6).rgb, 0.333);
float run = dot(Texture2DSampleLevel(Tar, TarSampler, float2(side.x / 9, side.y / 160), 4).rgb, 0.333);
float mean = dot(Texture2DSampleLevel(Tar, TarSampler, 0.5, 12).rgb, 0.333);
// 曬過幾年的白牆不會像新漆那麼白，陽光下才不會整片死白
float3 c = Color.rgb * lerp(1, 0.72, smoothstep(0.35, 0.65, dot(Color.rgb, 0.333))) * (1 + Grime * (0.28 * (grain / mean - 1) + 1.6 * (cloud / mean - 1)));
c *= 1 - Grime * 0.9 * (1 - level) * saturate(1.15 - run / mean) * float3(0.9, 1, 1.1);
// 潮濕處大片發灰，雨水順牆流下留黑痕：上緣清楚、往下漸淡。build 裡的 wall.py 有同一套算法可以預看
#define RND(a, b) frac(abs(sin((a) * 12.9898 + (b) * 78.233) * 43758.5453))
#define SOFT(got, uv) { float2 k0 = floor(uv), k1 = frac(uv); k1 = k1 * k1 * (3 - 2 * k1); got = lerp(lerp(RND(k0.x, k0.y), RND(k0.x + 1, k0.y), k1.x), lerp(RND(k0.x, k0.y + 1), RND(k0.x + 1, k0.y + 1), k1.x), k1.y); }
float2 wall = fmod(side, 512);  // 數字太大，亂數會不準
float wide1, wide2, wide3;
SOFT(wide1, wall / float2(3.7, 5.3))
SOFT(wide2, wall / float2(1.1, 1.9) + float2(9, 0))
SOFT(wide3, wall / float2(0.23, 0.5) + float2(0, 5))
float damp = smoothstep(0.42, 0.85, 0.5 * wide1 + 0.3 * wide2 + 0.2 * wide3);
float drip = 0;
for (int k = 0; k < 2; k++)
{
	float across = wall.x / (k ? 0.47 : 0.19), bend;
	SOFT(bend, float2(floor(across) * 7, wall.y * 1.3))
	across += 0.22 * bend;
	float i = floor(across), part = wall.y / 3.3 + RND(i, 3.7 + k), j = floor(part), fall = 1 - (part - j);
	float reach = 0.15 + 0.8 * RND(i, j + 11.3 + k), middle = (across - i - 0.5) / 0.2;
	drip += step(RND(i, j + 5.1 + k), 0.4) * exp(-middle * middle) * smoothstep(0, 0.03, fall) * saturate(1 - fall / reach) * (0.5 + 0.5 * RND(i, j + 2.9));
}
drip *= saturate(1.5 - length(GetTranslatedWorldPosition(Parameters) - ResolvedView.TranslatedWorldCameraOrigin) / 6000);  // 遠處太細會閃
c *= 1 - Grime * (1 - level) * min(drip * (0.4 + 0.6 * damp) + 0.55 * damp, 1.6) * float3(0.95, 0.95, 1.06);
// 凹凸依面的朝向投影，貼圖的上方對準世界的上方
float away = length(GetTranslatedWorldPosition(Parameters) - ResolvedView.TranslatedWorldCameraOrigin) * 0.01;
bool east = abs(Up.x) > abs(Up.y);
bool top = level > 0.5;
float2 face = (top ? p.xy : side) / Size;
float2 n = UnpackNormalMap(Texture2DSample(Bump, BumpSampler, face)).xy * Depth * saturate(1.4 - away / 80);
// 下載的牆面貼圖只有細顆粒，再疊一層幾公分大的抹痕，隔著馬路也看得到
n += UnpackNormalMap(Texture2DSampleBias(Coarse, CoarseSampler, (top ? p.xy : side) / 5, 1)).xy * Relief;
Normal = normalize(Up + (top ? float3(n.x, -n.y, 0) : east ? float3(0, n.x, -n.y) : float3(n.x, 0, -n.y)));
float wave = Uv.x * 6.2831853 / 0.2;
float seen = saturate(1.5 - 1.2 * fwidth(wave));
c *= 1 + 0.35 * clamp(n.y, -1, 1);  // 凹處略暗，沒有直射光的牆面也有層次
return c * (1 + Stripe * seen * 0.10 * sin(wave));  // 太深的話，經過時細條紋會一明一暗
)"));
		Shade->AdditionalOutputs.SetNum(1);
		Shade->AdditionalOutputs[0] = {TEXT("Normal"), CMOT_Float3};
		Shade->RebuildOutputs();
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("return"), MP_BaseColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Normal"), MP_Normal);
		Complete(Weathered, 0.88f);
	}

	/** 車頭的塑膠與烤漆。車子會動，凹凸要貼在車上，不能依世界位置。 */
	void MakeShell()
	{
		Shell = Make<UMaterial>(TEXT("Material/M_Shell"));
		Shell->TwoSided = true;
		Shell->bTangentSpaceNormal = false;
		auto* Color = Node<UMaterialExpressionVectorParameter>(Shell);
		Color->ParameterName = TEXT("Color");
		UMaterialEditingLibrary::ConnectMaterialProperty(Color, TEXT(""), MP_BaseColor);
		auto* Depth = Node<UMaterialExpressionScalarParameter>(Shell);
		Depth->ParameterName = TEXT("BumpDepth");
		Depth->DefaultValue = 0.5f;
		auto* Up = Node<UMaterialExpressionTransform>(Shell);
		Up->Input.Connect(0, Node<UMaterialExpressionVertexNormalWS>(Shell));
		Up->TransformSourceType = TRANSFORMSOURCE_World;
		Up->TransformType = TRANSFORM_Local;
		auto* Shade = Code(Shell, CMOT_Float3, {{TEXT("Up"), Up}, {TEXT("Local"), Node<UMaterialExpressionLocalPosition>(Shell)}, {TEXT("Bump"), Picture(Shell, TEXT("plastic_normal"))}, {TEXT("Depth"), Depth}}, TEXT(R"(
float3 w = pow(abs(normalize(Up)), 4);
w /= w.x + w.y + w.z;
float3 p = Local / 20;  // 每 20 公分一張，太細會糊成一片
float2 x = UnpackNormalMap(Texture2DSample(Bump, BumpSampler, p.yz)).xy;
float2 y = UnpackNormalMap(Texture2DSample(Bump, BumpSampler, p.xz)).xy;
float2 z = UnpackNormalMap(Texture2DSample(Bump, BumpSampler, p.xy)).xy;
return normalize(normalize(Up) + Depth * (w.x * float3(0, x.x, -x.y) + w.y * float3(y.x, 0, -y.y) + w.z * float3(z.x, -z.y, 0)));
)"));
		auto* Out = Node<UMaterialExpressionTransform>(Shell);
		Out->Input.Connect(0, Shade);
		Out->TransformSourceType = TRANSFORMSOURCE_Local;
		Out->TransformType = TRANSFORM_World;
		UMaterialEditingLibrary::ConnectMaterialProperty(Out, TEXT(""), MP_Normal);
		Complete(Shell, 0.5f, 0.5f);
	}

	/** 天氣用的材質。濕路面是蓋在鏡頭四周的兩層貼花，地圖本身的材質不必改。 */
	void MakeWeather()
	{
		auto Number = [&](UMaterial* Material, const TCHAR* Name, float Value)
		{
			auto* Out = Node<UMaterialExpressionScalarParameter>(Material);
			Out->ParameterName = Name;
			Out->DefaultValue = Value;
			return Out;
		};
		const FString Shared = TEXT(R"(
TIR_PLACE
float3 at = GetTranslatedWorldPosition(Parameters);
float away = length(at - ResolvedView.TranslatedWorldCameraOrigin) * 0.01;
float up = abs(normalize(cross(ddx(at), ddy(at))).z);  // 面朝上的程度，牆面不積水
float flat = smoothstep(0.55, 0.9, up);
float mean = dot(Texture2DSampleLevel(Tar, TarSampler, 0.5, 12).rgb, 0.333);
float broad = dot(Texture2DSampleLevel(Tar, TarSampler, place.xy / 31, 5).rgb, 0.333) / mean - 1;
float local = dot(Texture2DSampleLevel(Tar, TarSampler, place.yx / 9, 5).rgb, 0.333) / mean - 1;
float pool = smoothstep(0.02, 0.10, broad + 0.7 * local + 0.12 * Wet - 0.10) * smoothstep(0.985, 0.998, up) * smoothstep(0.3, 1, Wet);
float edge = 1 - smoothstep(230, 295, away);
)");
		for (bool bGloss : {false, true})
		{
			UMaterial* Film = Make<UMaterial>(bGloss ? TEXT("Material/M_WetGloss") : TEXT("Material/M_WetTint"));
			Film->MaterialDomain = MD_DeferredDecal;
			Film->BlendMode = BLEND_Translucent;
			Film->bTangentSpaceNormal = false;
			auto* Tar = Node<UMaterialExpressionTextureObjectParameter>(Film);
			Tar->ParameterName = TEXT("asphalt_color");
			Tar->Texture = LoadObject<UTexture2D>(nullptr, *(FString(Root) / TEXT("Texture/P_asphalt_color.P_asphalt_color")));
			Need(Tar->Texture != nullptr, TEXT("先做好一般的材質"));
			const TArray<TPair<const TCHAR*, UMaterialExpression*>> Inputs = {{TEXT("Tar"), Tar}, {TEXT("Wet"), Number(Film, TEXT("Wet"), 1)}, {TEXT("Rain"), Number(Film, TEXT("Rain"), 1)}, {TEXT("Seconds"), Node<UMaterialExpressionTime>(Film)}};
			if (!bGloss)
			{
				auto* Shade = Code(Film, CMOT_Float1, Inputs, *(Shared + TEXT("return edge * Wet * lerp(lerp(0.18, 0.42, flat), 0.72, pool);")));
				auto* Color = Node<UMaterialExpressionConstant3Vector>(Film);
				Color->Constant = FLinearColor(0.012f, 0.012f, 0.011f);
				UMaterialEditingLibrary::ConnectMaterialProperty(Color, TEXT(""), MP_BaseColor);
				UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT(""), MP_Opacity);
			}
			else
			{
				auto* Shade = Code(Film, CMOT_Float1, Inputs, *(Shared + TEXT(R"(
float2 tilt = 0;
if (Rain > 0.01 && away < 14)
{
	// 雨滴打在水面上的漣漪，兩層錯開
	for (int k = 0; k < 2; k++)
	{
		float2 p = place.xy * 5 + k * 0.5;
		int2 c = int2(floor(p));
		float clock = Seconds * 1.6;
		float4 r = float4(Rand3DPCG16(int3(c, k)), 0) / 65535.0;
		float t = frac(clock + r.x);
		float3 r2 = float3(Rand3DPCG16(int3(c, 7 + k + 2 * (int(clock + r.x) & 1023)))) / 65535.0;
		float2 d = frac(p) - 0.3 - 0.4 * r2.xy;
		float l = length(d) + 1e-4;
		float ring = sin(clamp((l - 0.42 * t) * 32, -6.2832, 6.2832)) * (1 - t) * (1 - smoothstep(0.3, 0.45, l));
		tilt += d / l * ring * step(r2.z, 0.25 + 0.75 * Rain);
	}
	tilt *= 0.30 * Rain * (1 - smoothstep(6, 14, away));
}
Normal = normalize(float3(tilt * lerp(0.35, 1, pool), 1));
Rough = lerp(0.26, 0.05, pool);
return edge * Wet * flat * lerp(0.62, 0.97, pool);
)")));
				Shade->AdditionalOutputs.SetNum(2);
				Shade->AdditionalOutputs[0] = {TEXT("Normal"), CMOT_Float3};
				Shade->AdditionalOutputs[1] = {TEXT("Rough"), CMOT_Float1};
				Shade->RebuildOutputs();
				auto* Shine = Node<UMaterialExpressionConstant>(Film);
				Shine->R = 0.5f;
				UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("return"), MP_Opacity);
				UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Normal"), MP_Normal);
				UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Rough"), MP_Roughness);
				UMaterialEditingLibrary::ConnectMaterialProperty(Shine, TEXT(""), MP_Specular);
			}
			Film->PostEditChange();
			Save(Film);
		}
		// 雨絲：畫在幾層圓筒的內側，圓筒的軸就是雨滴飛來的方向
		UMaterial* Drops = Make<UMaterial>(TEXT("Material/M_Rain"));
		Drops->BlendMode = BLEND_Translucent;
		Drops->TwoSided = true;
		Drops->TranslucencyLightingMode = TLM_VolumetricNonDirectional;  // 白天跟天光、晚上跟車燈與路燈
		Drops->bEnableResponsiveAA = true;
		auto* White = Node<UMaterialExpressionConstant3Vector>(Drops);
		White->Constant = FLinearColor(0.85f, 0.88f, 0.9f);
		UMaterialEditingLibrary::ConnectMaterialProperty(White, TEXT(""), MP_BaseColor);
		auto* Streak = Code(Drops, CMOT_Float1, {{TEXT("Local"), Node<UMaterialExpressionLocalPosition>(Drops)}, {TEXT("Radius"), Number(Drops, TEXT("Radius"), 2)}, {TEXT("Long"), Number(Drops, TEXT("Long"), 24)}, {TEXT("Seed"), Number(Drops, TEXT("Seed"), 0)}, {TEXT("Fall"), Number(Drops, TEXT("Fall"), 0)}, {TEXT("Rain"), Number(Drops, TEXT("Rain"), 1)}}, TEXT(R"(
float h = Local.z / 50;
float around = 6.2831853 * Radius;
float columns = floor(around / (0.05 * sqrt(Radius)));
float x = (atan2(Local.y, Local.x) / 6.2831853 + 0.5) * columns;
int c = int(min(floor(x), columns - 1));
float3 r = float3(Rand3DPCG16(int3(c, int(Seed), 1))) / 65535.0;
float y = (Local.z * 0.01 * Long + Fall) / 1.5 + r.x;
float3 q = float3(Rand3DPCG16(int3(c, int(floor(y)) & 63, int(Seed) + 2))) / 65535.0;
float s = frac(y) * 1.5, len = 0.22 + 0.3 * q.y;
float side = abs(frac(x) - 0.5 - 0.6 * (q.z - 0.5)) * around / columns;
float away = length(GetTranslatedWorldPosition(Parameters) - ResolvedView.TranslatedWorldCameraOrigin) * 0.01;
float pixel = away * 2 * ResolvedView.ViewSizeAndInvSize.z / ResolvedView.ViewToClip[0][0];
float thin = 0.0036, wide = max(thin, pixel);  // 比一個畫素細的時候改成變淡，不會閃
float seen = (1 - smoothstep(0.4, 1, side / wide)) * thin / wide;
seen *= smoothstep(0, 0.04, s) * (1 - smoothstep(0.5 * len, len, s)) * step(q.x, 0.55 * Rain);
return saturate(1.0 * seen * (1 - smoothstep(0.55, 0.95, abs(h))));
)"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Streak, TEXT(""), MP_Opacity);
		Complete(Drops, 0.5f, 0);
		// 月亮與星星用 CelestialVault 的材質，只調整亮度。遊戲的陽光是 8，不是真實的十幾萬
		auto Copy = [&](const TCHAR* Name, const TCHAR* From, std::initializer_list<TPair<const TCHAR*, float>> Values)
		{
			auto* Parent = LoadObject<UMaterialInterface>(nullptr, From);
			Need(Parent != nullptr, FString(TEXT("找不到 ")) + From);
			auto* Out = Make<UMaterialInstanceConstant>(Name);
			Out->SetParentEditorOnly(Parent);
			for (const auto& One : Values)
			{
				Out->SetScalarParameterValueEditorOnly(FName(One.Key), One.Value);
			}
			Out->PostEditChange();
			Save(Out);
		};
		Copy(TEXT("Material/MI_Moon"), TEXT("/CelestialVault/Materials/MI_Moon.MI_Moon"), {{TEXT("Brightness"), 0.5f}});
		Copy(TEXT("Material/MI_Star"), TEXT("/CelestialVault/Materials/MI_Stars_EnergyConservative.MI_Stars_EnergyConservative"), {{TEXT("MagnitudeOffset"), -2.5f}});
		auto* Catalog = LoadObject<UDataTable>(nullptr, TEXT("/CelestialVault/Data/DT_HYGCatalog_10K.DT_HYGCatalog_10K"));
		Need(Catalog != nullptr, TEXT("找不到星表"));
		UPackage* Package = CreatePackage(*(FString(Root) / TEXT("Sky/Stars")));
		UObject* List = StaticDuplicateObject(Catalog, Package, TEXT("Stars"), RF_Public | RF_Standalone);
		FAssetRegistryModule::AssetCreated(List);
		Save(List);
		if (GShaderCompilingManager)
		{
			GShaderCompilingManager->FinishAllCompilation();
		}
	}

	/** 地表：陸地依坡度與起伏混色。高度剛好為 0 的平面是海，往下壓成海床，水面由 Water 外掛負責。 */
	UMaterial* MakeGround(const TCHAR* Name, bool bLand, bool bHole)
	{
		UMaterial* Out = Make<UMaterial>(Name);
		Out->bTangentSpaceNormal = false;
		auto Weight = [&](const TCHAR* Layer) -> UMaterialExpression*
		{
			if (!bLand)
			{
				auto* Zero = Node<UMaterialExpressionConstant>(Out);
				Zero->R = 0;
				return Zero;
			}
			auto* Sample = Node<UMaterialExpressionLandscapeLayerSample>(Out);
			Sample->ParameterName = Layer;
			Sample->PreviewWeight = 0;
			return Sample;
		};
		auto* Shade = Code(Out, CMOT_Float3, {{TEXT("Up"), Node<UMaterialExpressionVertexNormalWS>(Out)}, {TEXT("Seconds"), Node<UMaterialExpressionTime>(Out)}, {TEXT("Shore"), Weight(TEXT("Shore"))}, {TEXT("Verge"), Weight(TEXT("Verge"))}, {TEXT("Wood"), Weight(TEXT("Trees"))},
			{TEXT("Paddy"), Weight(TEXT("Paddy"))}, {TEXT("Ripe"), Weight(TEXT("Ripe"))}, {TEXT("Soil"), Weight(TEXT("Soil"))}, {TEXT("Paved"), Weight(TEXT("Paved"))}, {TEXT("Sand"), Weight(TEXT("Sand"))}, {TEXT("Water"), Weight(TEXT("Water"))}, {TEXT("Tar"), Picture(Out, TEXT("asphalt_color"))},
			{TEXT("Turf"), Picture(Out, TEXT("grassland_color"))}, {TEXT("TurfN"), Picture(Out, TEXT("grassland_normal"))}, {TEXT("Stone"), Picture(Out, TEXT("gravel_color"))}, {TEXT("StoneN"), Picture(Out, TEXT("gravel_normal"))}, {TEXT("Coral"), Picture(Out, TEXT("coral_color"))}, {TEXT("CoralN"), Picture(Out, TEXT("coral_normal"))}}, TEXT(R"(
FWSVector3 World = GetWorldPosition(Parameters);
float height = WSDemote(World).z;
TIR_PLACE
float2 p = place.xy;
float away = length(GetTranslatedWorldPosition(Parameters) - ResolvedView.TranslatedWorldCameraOrigin) * 0.01;
Normal = Up;
Rough = 0.92;
Shine = 0.2;
float3 bed = float3(0.40, 0.37, 0.28) * (0.5 + dot(Texture2DSample(Stone, StoneSampler, p / 6).rgb, 0.4));  // 珊瑚礁海床
if (height < -150)
{
	return bed;
}
float a = sin(p.x * 0.0214757 + 1.7 * sin(p.y * 0.0128854)) * sin(p.y * 0.0171806 + 1.3 * sin(p.x * 0.0110447));
float b = sin(p.x * 0.3099 + 2.1 * sin(p.y * 0.1902)) * sin(p.y * 0.2700 + 1.9 * sin(p.x * 0.2301));
float t = saturate(0.5 + 0.35 * a + 0.12 * b);
// 同一張貼圖以兩種大小疊用，遠看才不會有重複的格子
float2 q = p / 2.5, wide = float2(p.y, p.x) / 20;
float3 turf = Texture2DSample(Turf, TurfSampler, q).rgb * (0.45 + 1.6 * dot(Texture2DSample(Turf, TurfSampler, wide).rgb, 0.45));
turf = dot(turf, float3(0.3, 0.5, 0.2)) * lerp(float3(0.50, 0.80, 0.28), float3(0.72, 0.86, 0.36), t);
float3 stone = Texture2DSample(Stone, StoneSampler, p / 2).rgb;
float bare = saturate(max(Verge * 1.5 - 0.3 + 0.35 * b, Shore * 2.4 - 0.75 + 0.2 * b));
float steep = saturate((0.90 - Up.z) * 4);
float3 c = lerp(turf, turf * float3(0.55, 0.62, 0.5), steep);
c *= lerp(1, float3(0.34, 0.46, 0.32), saturate(Wood * 1.3 - 0.15));  // 樹林底下較暗，遠看才會連成一片
c = lerp(c, stone * float3(0.75, 0.72, 0.66), bare);
float3 bump = lerp(UnpackNormalMap(Texture2DSample(TurfN, TurfNSampler, q)).xyz, UnpackNormalMap(Texture2DSample(StoneN, StoneNSampler, p / 2)).xyz, bare);
// 農田：稻子之間看得到的土與水，遠處稻叢不再生成時以同色銜接
float reach = saturate(away / 90 - 0.4);
float ground = dot(turf, 0.333) * 5;
c = lerp(c, lerp(float3(0.030, 0.038, 0.018), float3(0.085, 0.165, 0.030), reach) * (0.7 + 0.3 * ground), Paddy);
c = lerp(c, lerp(float3(0.075, 0.062, 0.030), float3(0.270, 0.215, 0.062), reach) * (0.7 + 0.3 * ground), Ripe);
float furrow = p.x * 0.8 + p.y * 0.6;
float ridge = sin(furrow * 6.2831853 / 1.1) * saturate(1.4 - away / 60);
c = lerp(c, float3(0.115, 0.080, 0.050) * (0.6 + 0.9 * dot(stone, 0.8)) * (1 + 0.28 * ridge), Soil);
float slab = dot(Texture2DSample(Tar, TarSampler, p / 3).rgb, 0.333) + dot(Texture2DSample(Tar, TarSampler, p.yx / 17).rgb, 0.333);
c = lerp(c, float3(0.30, 0.295, 0.28) * (0.45 + 1.7 * slab), Paved);
float shelf = min(Verge, Sand);  // 潮間帶的礁岩平台：碎石與沙同時標滿的地方
float3 slope = 0, dune = 0;
BRANCH
if (Sand > 0.02)
{
	struct FShore
	{
		float Random(int2 v)
		{
			uint2 u = uint2(uint(v.x), uint(v.y)) * uint2(1597334673u, 3812015801u);
			return float((u.x ^ u.y) * 1597334673u >> 8) / 16777216.0;
		}
		float Noise(float2 v)
		{
			int2 i = int2(floor(v));
			float2 f = v - floor(v);
			f = f * f * (3 - 2 * f);
			return lerp(lerp(Random(i), Random(i + int2(1, 0)), f.x), lerp(Random(i + int2(0, 1)), Random(i + int2(1, 1)), f.x), f.y);
		}
		// 沙面的高低，單位公尺：風吹浪打的緩丘與淺窪
		float Dune(float2 v)
		{
			return 0.11 * Noise(v / 2.3) + 0.045 * Noise(v / 0.8 + 11) + 0.018 * Noise(v / 0.27 + 37) + 0.006 * Noise(v / 0.09 + 71);
		}
		// 散落的碎珊瑚與貝殼，每格最多一塊。much 為有碎塊的比例，回傳 (有沒有, 深淺)
		float2 Bits(float2 v, float much)
		{
			int2 i = int2(floor(v));
			float2 f = v - floor(v) - 0.5 - 0.3 * float2(Random(i + 101) - 0.5, Random(i + 211) - 0.5);
			float turn = 6.28 * Random(i + 307);
			f = float2(f.x * cos(turn) + f.y * sin(turn), 2.0 * (f.y * cos(turn) - f.x * sin(turn)));
			return float2(Random(i) < much ? smoothstep(0.42, 0.30, length(f)) : 0, Random(i + 401));
		}
		// 岩面的高低，單位公尺。手掌大小以下的溶蝕坑在貼圖裡
		float Rock(float2 v)
		{
			float2 w = v + 0.5 * float2(Noise(v / 1.9), Noise(v / 1.9 + 41));
			float big = Noise(w / 2.7) + 0.4 * (Noise(w / 1.0 + 5) - 0.5);
			float crack = saturate(abs(Noise(w / 1.5 + 17) - 0.5) * 8 + 3.5 * (Noise(v / 2.9 + 31) - 0.42));  // 裂縫斷斷續續，寬窄不一
			return 0.24 * smoothstep(0.34, 0.62, big) + 0.10 * Noise(w / 0.55) + 0.10 * crack;
		}
	};
	FShore Coast;
	float reach = max(0.03, away * 0.002);  // 遠處取較寬的差，不會閃
	float patchy = Coast.Noise(p / 7.3);
	float grain = dot(stone, 0.6);

	// 珊瑚與貝殼碎屑的白沙灘，近水處較濕較深
	float rest = Coast.Dune(p);
	dune = float3(rest - Coast.Dune(p + float2(reach, 0)), rest - Coast.Dune(p + float2(0, reach)), 0) / reach * saturate(1.2 - away / 90);
	float3 beach = float3(0.70, 0.655, 0.55) * (0.6 + 0.8 * grain) * (0.86 + 0.28 * Coast.Noise(p / 1.7 + 3)) * lerp(float3(1, 0.97, 0.92), float3(1, 1, 1), patchy);
	// 每次漲潮在不同高度留下一道碎珊瑚與海草
	float line_ = height + 26 * (Coast.Noise(p / 5.1 + 7) - 0.5) + 9 * (Coast.Noise(p / 0.9 + 13) - 0.5);
	float left = max(exp(-pow((line_ - 62) / 5, 2)), 0.8 * exp(-pow((line_ - 104) / 6, 2)));
	float much = 0.02 + 0.5 * left + 0.10 * smoothstep(0.6, 0.8, patchy);
	float2 large = Coast.Bits(p / 0.07, 0.6 * much), small = Coast.Bits(p / 0.028 + 0.5, much);
	float2 bits = large.x > small.x ? large : small;
	beach = lerp(beach, lerp(float3(0.82, 0.79, 0.72), float3(0.40, 0.31, 0.24), bits.y * bits.y), 0.9 * bits.x * saturate(1.4 - away / 25));
	beach *= 1 - 0.16 * left * saturate(away / 25 - 0.4);  // 遠處看不到一塊塊的，只剩一道較深的線
	beach = lerp(beach, float3(0.17, 0.125, 0.07), 0.65 * left * smoothstep(0.54, 0.66, 0.45 * Coast.Noise(p / 0.21 + 29) + 0.3 * Coast.Noise(p / float2(0.02, 0.06)) + 0.25 * Coast.Noise(p / float2(0.05, 0.017) + 5)));
	c = lerp(c, beach * lerp(0.62, 1, saturate((line_ - 12) / 40)), Sand);
	Rough = lerp(Rough, lerp(0.45, 0.95, saturate((line_ - 12) / 40)), Sand);

	// 高低不平的珊瑚礁石灰岩，布滿溶蝕的坑洞與裂縫，凹處積白沙、長藻類
	if (shelf > 0.3)
	{
		float h = Coast.Rock(p);
		float level = saturate(h / 0.44);  // 0 是溝底，1 是岩頂
		slope = float3(h - Coast.Rock(p + float2(reach, 0)), h - Coast.Rock(p + float2(0, reach)), 0) / reach;
		slope *= min(1, 1.6 / max(length(slope), 0.001)) * saturate(1.3 - away / 260);
		float3 pits = UnpackNormalMap(Texture2DSample(CoralN, CoralNSampler, p / 1.7)).xyz;
		slope += float3(pits.x, -pits.y, 0) * saturate(1.3 - away / 70);
		// 和沙灘交界處依岩面高低參差，不是一條直線
		shelf = saturate((shelf - 0.62 + 0.5 * (level - 0.5) + 0.3 * (patchy - 0.5)) * 7);
		// 同一張貼圖以兩種大小疊用，不會有重複的格子
		float3 rock = Texture2DSample(Coral, CoralSampler, p / 1.7).rgb * (0.5 + 2.8 * dot(Texture2DSample(Coral, CoralSampler, p.yx / 6.1).rgb, 0.333));
		rock *= lerp(0.45, 1.15, smoothstep(0.15, 0.95, level));
		rock = lerp(rock, rock * float3(0.62, 0.85, 0.36), 0.8 * smoothstep(0.45, 0.7, Coast.Noise(p / 3.1 + 9)) * smoothstep(0.95, 0.45, level));
		float grit = smoothstep(0.42, 0.30, level) * smoothstep(0.50, 0.62, patchy);
		rock = lerp(rock, float3(0.56, 0.52, 0.43) * (0.7 + 0.5 * grain), grit);
		slope *= 1 - 0.8 * grit;
		c = lerp(c, rock * lerp(0.62, 1, saturate(height / 70)), shelf);
		Rough = lerp(Rough, lerp(0.38, 0.9, saturate(height / 60 + level - 0.5)), shelf);
	}
	else
	{
		shelf = 0;
	}
}
else
{
	shelf = 0;
}
Normal = normalize(Up + float3(bump.x, -bump.y, 0) * saturate(1.2 - away / 150) * (1 - 0.8 * max(Paved, Sand)) + dune * Sand * (1 - shelf) + slope * shelf);
float wet = saturate(Water * 2 - 0.5);
if (wet > 0)
{
	const float k = 6.2831853 / 1024;
	float2 ripple = 0.02 * float2(cos(k * (331 * p.x + 97 * p.y) - Seconds * 1.7), cos(k * (-151 * p.x + 283 * p.y) - Seconds * 1.4)) * saturate(1 - away / 120);
	Normal = normalize(lerp(Normal, float3(ripple, 1), wet));
	Rough = lerp(Rough, 0.12, wet);
	c = lerp(c, float3(0.060, 0.062, 0.050), wet);  // 濁水溪帶泥沙
}
Rough = lerp(Rough, 0.45, Paddy * (1 - reach));
// 水面下漸漸換成海床，每處深淺不一
float under = smoothstep(-15, -100, height + 45 * a * b);
Normal = normalize(lerp(Normal, Up, under));
return lerp(c, bed, under);
)"));
		Shade->AdditionalOutputs.SetNum(3);
		Shade->AdditionalOutputs[0] = {TEXT("Normal"), CMOT_Float3};
		Shade->AdditionalOutputs[1] = {TEXT("Rough"), CMOT_Float1};
		Shade->AdditionalOutputs[2] = {TEXT("Shine"), CMOT_Float1};
		Shade->RebuildOutputs();
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("return"), MP_BaseColor);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Normal"), MP_Normal);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Rough"), MP_Roughness);
		UMaterialEditingLibrary::ConnectMaterialProperty(Shade, TEXT("Shine"), MP_Specular);
		// 離岸越遠越深，最深 8 m
		auto* Sink = Code(Out, CMOT_Float3, {{TEXT("Up"), Node<UMaterialExpressionVertexNormalWS>(Out)}, {TEXT("Shore"), Weight(TEXT("Shore"))}}, TEXT(R"(
if (abs(WSDemote(GetWorldPosition(Parameters)).z) > 1 || Up.z < 0.9999)
{
	return 0;
}
return float3(0, 0, -clamp(-360 * log(max(Shore, 0.004)), 10, 800));
)"));
		UMaterialEditingLibrary::ConnectMaterialProperty(Sink, TEXT(""), MP_WorldPositionOffset);
		if (bLand)
		{
			auto* Spread = Node<UMaterialExpressionLandscapeGrassOutput>(Out);
			Spread->GrassTypes.Reset();
			for (const auto& Pair : Growth)
			{
				FGrassInput& One = Spread->GrassTypes.Emplace_GetRef(FName(Pair.Key));
				One.GrassType = Pair.Value;
				One.Input.Connect(0, Weight(*Pair.Key));
			}
		}
		if (bHole)
		{
			Out->BlendMode = BLEND_Masked;
			UMaterialEditingLibrary::ConnectMaterialProperty(Node<UMaterialExpressionLandscapeVisibilityMask>(Out), TEXT(""), MP_OpacityMask);
		}
		Out->SetUsageByFlag(MATUSAGE_InstancedStaticMeshes, true);
		Out->PostEditChange();
		Save(Out);
		return Out;
	}

	/** 會自動長出來的草與樹。模型要先建立，地表材質才能引用。 */
	void MakeGrowth()
	{
		struct FKind { const TCHAR* Layer; const TCHAR* Mesh; int32 Lods; float Density; int32 Near; int32 Out; float Low; float High; };
		// Density 為每 100 平方公尺的數量，距離為公分
		TArray<FKind> Kinds = {
			{TEXT("Grass"), TEXT("grass_short"), 0, 420, 2200, 4200, 0.8f, 1.35f},
			{TEXT("Grass"), TEXT("grass_mid"), 0, 150, 4000, 7500, 0.75f, 1.3f},
			{TEXT("Grass"), TEXT("grass_tall"), 0, 9, 9000, 15000, 0.7f, 1.2f},
			{TEXT("Palms"), TEXT("coconut"), 1, 0.12f, 45000, 60000, 0.8f, 1.15f},
			{TEXT("Paddy"), TEXT("rice_green"), 0, 420, 3000, 5000, 0.85f, 1.1f},
			{TEXT("Paddy"), TEXT("rice_green_far"), 0, 60, 14000, 20000, 0.85f, 1.1f},
			{TEXT("Ripe"), TEXT("rice_ripe"), 0, 420, 3000, 5000, 0.85f, 1.1f},
			{TEXT("Ripe"), TEXT("rice_ripe_far"), 0, 60, 14000, 20000, 0.85f, 1.1f},
			{TEXT("Orchard"), TEXT("banana"), 1, 5, 25000, 35000, 0.8f, 1.2f},
			{TEXT("Orchard"), TEXT("areca_a"), 3, 1.5f, 40000, 55000, 0.85f, 1.1f}};
		if (FPaths::FileExists(Dir / TEXT("mesh/macaranga_a_lod0.glb")))  // 小島的次生林：血桐、構樹、銀合歡為主。比例是估計，總密度和下面那組相同
		{
			Kinds.Append({
				{TEXT("Trees"), TEXT("leucaena_a"), 3, 0.8f, 70000, 90000, 0.7f, 1.2f},
				{TEXT("Trees"), TEXT("leucaena_b"), 3, 0.6f, 40000, 55000, 0.7f, 1.3f},
				{TEXT("Trees"), TEXT("macaranga_a"), 3, 0.35f, 70000, 90000, 0.75f, 1.2f},
				{TEXT("Trees"), TEXT("macaranga_b"), 3, 0.4f, 40000, 55000, 0.7f, 1.3f},
				{TEXT("Trees"), TEXT("mulberry_a"), 3, 0.4f, 70000, 90000, 0.7f, 1.2f},
				{TEXT("Trees"), TEXT("mulberry_b"), 3, 0.35f, 40000, 55000, 0.7f, 1.3f},
				{TEXT("Trees"), TEXT("realistic_tree"), 3, 0.35f, 70000, 90000, 0.7f, 1.2f},
				{TEXT("Trees"), TEXT("broadleaf"), 3, 0.25f, 70000, 90000, 0.7f, 1.2f},
				{TEXT("Trees"), TEXT("bamboo"), 2, 0.15f, 35000, 45000, 0.8f, 1.3f},
				{TEXT("Trees"), TEXT("banana"), 1, 0.1f, 15000, 20000, 0.8f, 1.3f}});
		}
		else
		{
			Kinds.Append({
				{TEXT("Trees"), TEXT("realistic_tree"), 3, 0.8f, 70000, 90000, 0.7f, 1.35f},
				{TEXT("Trees"), TEXT("broadleaf"), 3, 0.35f, 70000, 90000, 0.7f, 1.2f},
				{TEXT("Trees"), TEXT("mahogany_b"), 3, 0.5f, 70000, 90000, 0.7f, 1.15f},
				{TEXT("Trees"), TEXT("mahogany_c"), 3, 1.5f, 70000, 90000, 0.7f, 1.3f},
				{TEXT("Trees"), TEXT("bamboo"), 2, 0.35f, 35000, 45000, 0.8f, 1.3f},
				{TEXT("Trees"), TEXT("banana"), 1, 0.25f, 15000, 20000, 0.8f, 1.3f}});
		}
		for (const FKind& Kind : Kinds)
		{
			TArray<FString> Files;
			for (int32 K = 0; K < Kind.Lods; K++)
			{
				Files.Add(FString::Printf(TEXT("%s_lod%d"), Kind.Mesh, K));
			}
			if (!Meshes.Contains(Kind.Mesh)) Mesh(Kind.Mesh, Files.Num() ? Files : TArray<FString>{Kind.Mesh}, false);
			ULandscapeGrassType*& Type = Growth.FindOrAdd(Kind.Layer);
			if (!Type)
			{
				Type = Make<ULandscapeGrassType>(FString(TEXT("Material/Grow_")) + Kind.Layer);
				Type->GrassVarieties.Reset();
			}
			FGrassVariety& One = Type->GrassVarieties.AddDefaulted_GetRef();
			One.GrassMesh = Find(Kind.Mesh);
			One.GrassDensity = Kind.Density;
			One.StartCullDistance = Kind.Near;
			One.EndCullDistance = Kind.Out;
			One.ScaleX = FFloatInterval(Kind.Low, Kind.High);
			One.bUseGrid = true;
			One.PlacementJitter = 1;
			One.RandomRotation = true;
			One.AlignToSurface = false;
			One.bCastDynamicShadow = Kind.Density < 200;
			One.InstanceWorldPositionOffsetDisableDistance = Kind.Lods ? 20000 : 0;
			One.ShadowCacheInvalidationBehavior = EShadowCacheInvalidationBehavior::Static;  // 草木搖動時影子不跟著重畫
		}
		for (const auto& Pair : Growth)
		{
			Pair.Value->PostEditChange();
			Save(Pair.Value);
		}
	}

	ULandscapeLayerInfoObject* Layer(const FString& Name)
	{
		if (ULandscapeLayerInfoObject** Found = Layers.Find(Name))
		{
			return *Found;
		}
		const FString Path = TEXT("Material/Layer_") + Name;
		auto* Out = LoadObject<ULandscapeLayerInfoObject>(nullptr, *FString::Printf(TEXT("%s/%s.Layer_%s"), Root, *Path, *Name), nullptr, LOAD_NoWarn | LOAD_Quiet);
		if (!Out)
		{
			Out = Make<ULandscapeLayerInfoObject>(Path);
			Out->SetLayerName(FName(Name), false);
			Out->SetBlendMethod(ELandscapeTargetLayerBlendMethod::None, false);
			Save(Out);
		}
		return Layers.Add(Name, Out);
	}

	UTexture2D* Image(const FGlb& Glb, int32 TextureIndex, bool bNormal = false)
	{
		const int32 Source = Whole(Glb.Entry(TEXT("textures"), TextureIndex), TEXT("source"));
		int32 Size = 0;
		const uint8* Raw = Glb.View(Whole(Glb.Entry(TEXT("images"), Source), TEXT("bufferView")), &Size);
		const uint32 Key = FCrc::MemCrc32(Raw, Size);
		if (UTexture2D** Found = Textures.Find(Key))
		{
			return *Found;
		}
		FImage Decoded;
		Need(FImageUtils::DecompressImage(Raw, Size, Decoded), TEXT("貼圖無法解碼"));
		UTexture2D* Texture = Make<UTexture2D>(FString::Printf(TEXT("Texture/T_%08x"), Key));
		if (!bNormal)
		{
			Decoded.ChangeFormat(ERawImageFormat::BGRA8, EGammaSpace::sRGB);
		}
		// 透明處的底色換成葉子的顏色，縮小後葉緣才不會泛白
		if (bNormal)
		{
			Decoded.GammaSpace = EGammaSpace::Linear;
			Decoded.ChangeFormat(ERawImageFormat::BGRA8, EGammaSpace::Linear);
			Texture->Source.Init(Decoded);
			Texture->SRGB = false;
			Texture->CompressionSettings = TC_Normalmap;
			Texture->bFlipGreenChannel = true;  // glTF 的綠色朝上，引擎的朝下
			Texture->MaxTextureSize = 1024;
			Texture->PostEditChange();
			Save(Texture);
			return Textures.Add(Key, Texture);
		}
		TArrayView64<FColor> Pixels = Decoded.AsBGRA8();
		// 用鄰近的不透明處填，不用整張的平均：同一張圖裡有枯葉與果序時，平均色會讓綠葉遠看變成褐色
		TArray<FVector4f> Near;  // 色彩乘上份量，份量在 W
		Near.SetNumUninitialized(Pixels.Num());
		bool bClear = false, bOpaque = false;
		for (int64 K = 0; K < Pixels.Num(); K++)
		{
			const FColor& P = Pixels[K];
			Near[K] = P.A > 200 ? FVector4f(P.R, P.G, P.B, 1) : FVector4f(0, 0, 0, 0);
			bClear |= P.A < 60;
			bOpaque |= P.A > 200;
		}
		if (bClear && bOpaque)
		{
			TArray<TArray<FVector4f>> Steps;  // 每一層長寬減半，直到剩一格
			TArray<FIntPoint> Sizes;
			Steps.Add(MoveTemp(Near));
			Sizes.Add(FIntPoint(Decoded.SizeX, Decoded.SizeY));
			while (Sizes.Last().X > 1 || Sizes.Last().Y > 1)
			{
				const FIntPoint Big = Sizes.Last(), Small((Big.X + 1) / 2, (Big.Y + 1) / 2);
				TArray<FVector4f> Next;
				Next.Init(FVector4f(0, 0, 0, 0), Small.X * Small.Y);
				const TArray<FVector4f>& Last = Steps.Last();
				for (int32 Y = 0; Y < Big.Y; Y++)
				{
					for (int32 X = 0; X < Big.X; X++)
					{
						Next[Y / 2 * Small.X + X / 2] += Last[Y * Big.X + X];
					}
				}
				Steps.Add(MoveTemp(Next));
				Sizes.Add(Small);
			}
			for (int32 Y = 0; Y < Sizes[0].Y; Y++)
			{
				for (int32 X = 0; X < Sizes[0].X; X++)
				{
					FColor& P = Pixels[int64(Y) * Sizes[0].X + X];
					if (P.A >= 60)
					{
						continue;
					}
					int32 K = 1;
					while (K < Steps.Num() - 1 && Steps[K][(Y >> K) * Sizes[K].X + (X >> K)].W < 1)
					{
						K++;
					}
					const FVector4f& C = Steps[K][(Y >> K) * Sizes[K].X + (X >> K)];
					P = FColor(C.X / C.W, C.Y / C.W, C.Z / C.W, P.A);
				}
			}
		}
		Texture->Source.Init(Decoded);
		Texture->SRGB = true;
		Texture->MaxTextureSize = 1024;
		Texture->bDoScaleMipsForAlphaCoverage = true;  // 縮小後保留葉子的覆蓋面積，遠處的樹才不會只剩枝幹
		Texture->AlphaCoverageThresholds = FVector4(0, 0, 0, 0.3333);
		Texture->PostEditChange();
		Save(Texture);
		return Textures.Add(Key, Texture);
	}

	UMaterialInterface* Material(const FGlb& Glb, int32 Index)
	{
		const TSharedPtr<FJsonObject> Item = Glb.Entry(TEXT("materials"), Index);
		const FString Name = Item->GetStringField(TEXT("name"));
		if (Name == TEXT("M_Far"))
		{
			return Far;
		}
		if (Name.StartsWith(TEXT("M_Bike_Glass")))
		{
			return Mirror;
		}
		if (Name == TEXT("M_Road_Asphalt"))
		{
			return Asphalt;
		}
		if (Name == TEXT("M_Road_Side"))
		{
			return Verge;
		}
		if (Name == TEXT("M_Road_White") || Name == TEXT("M_Road_Yellow"))
		{
			if (UMaterialInterface** Found = Materials.Find(Name))
			{
				return *Found;
			}
			auto* Line = Make<UMaterialInstanceConstant>(TEXT("Material/") + Name + TEXT("_Worn"));
			Line->SetParentEditorOnly(Asphalt);
			Line->SetVectorParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Paint")), Name == TEXT("M_Road_White") ? FLinearColor(0.72f, 0.71f, 0.66f) : FLinearColor(0.70f, 0.40f, 0.04f));
			Line->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Cover")), 1);
			Line->PostEditChange();
			Save(Line);
			return Materials.Add(Name, Line);
		}
		if (Name == TEXT("M_Grass"))
		{
			return Grass;
		}
		if (Name == TEXT("M_Rice"))
		{
			return Rice;
		}
		if (Name == TEXT("M_Rice_Ripe"))
		{
			return Ripe;
		}
		const TSharedPtr<FJsonObject> Surface = Item->GetObjectField(TEXT("pbrMetallicRoughness"));
		const TSharedPtr<FJsonObject>* Picture = nullptr;
		FString Mode;
		const bool bMask = Item->TryGetStringField(TEXT("alphaMode"), Mode) && Mode == TEXT("MASK");
		UTexture2D* Texture = nullptr;
		if (Surface->TryGetObjectField(TEXT("baseColorTexture"), Picture))
		{
			Texture = Image(Glb, Whole(*Picture, TEXT("index")));
		}
		UTexture2D* Bump = nullptr;
		if (Item->TryGetObjectField(TEXT("normalTexture"), Picture))
		{
			Bump = Image(Glb, Whole(*Picture, TEXT("index")), true);
		}
		FLinearColor Color = FLinearColor::White;
		const TArray<TSharedPtr<FJsonValue>>* Values = nullptr;
		if (Surface->TryGetArrayField(TEXT("baseColorFactor"), Values))
		{
			Color = FLinearColor((*Values)[0]->AsNumber(), (*Values)[1]->AsNumber(), (*Values)[2]->AsNumber());
		}
		if (Name == TEXT("M_Town_Sign") || Name == TEXT("M_Town_LitSign"))
		{
			Texture = Photo(TEXT("signs"));
		}
		const bool bTin = Name.StartsWith(TEXT("M_Town_Tin_"));
		// 下載的樓房沒有貼圖，淺色的部分就是牆面與磁磚
		const bool bHouse = !Texture && (Name.StartsWith(TEXT("M_apartment_")) || Name.StartsWith(TEXT("M_cornershop_")) || Name.StartsWith(TEXT("M_shophouse_"))) && FMath::Min3(Color.R, Color.G, Color.B) > 0.4f;
		const bool bWall = bHouse || Name.StartsWith(TEXT("M_Town_Wall_"));
		const bool bTile = Name.StartsWith(TEXT("M_Town_Wall_tile_"));  // 貼小口磚的外牆
		const bool bRail = Name == TEXT("M_Town_Rail");
		const bool bShell = Name == TEXT("M_Bike_White") || Name == TEXT("M_Bike_Black") || Name == TEXT("M_Bike_Rubber") || Name == TEXT("M_Bike_Steel") || Name == TEXT("M_Rider_Sleeve") || Name.StartsWith(TEXT("M_Cloth_"));
		const bool bWorn = bRail || bTin || bWall || Name == TEXT("M_Bridge_Concrete") || Name == TEXT("M_Street_Concrete") || Name == TEXT("M_Town_Concrete");
		const FString Key = Name + FString::Printf(TEXT("_%08x"), FCrc::StrCrc32(*(Color.ToString() + GetNameSafe(Texture) + (Bump ? Bump->GetName() : FString()))));
		if (UMaterialInterface** Found = Materials.Find(Key))
		{
			return *Found;
		}
		auto* Instance = Make<UMaterialInstanceConstant>(TEXT("Material/") + Key);
		Instance->SetParentEditorOnly(Name.StartsWith(TEXT("M_Glow_")) ? Glow : Texture ? (bMask ? Masked : Textured) : bWorn ? Weathered : bShell ? Shell : Solid);
		if (Texture)
		{
			Instance->SetTextureParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Color")), Texture);
			Instance->SetVectorParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Tint")), Color);
			if (Bump)
			{
				Instance->SetTextureParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Bump")), Bump);
			}
		}
		else
		{
			Instance->SetVectorParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Color")), Color);
			if (bWorn)
			{
				Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Stripe")), bTin ? 1 : 0);
				Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Grime")), bRail || bHouse ? 0.2f : bTin ? 0.35f : bWall ? 0.4f : 0.7f);
				if (bRail || bTin || bWall)
				{
					Instance->SetTextureParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Bump")), Photo(bTile ? TEXT("tile_normal") : bWall ? TEXT("plaster_normal") : TEXT("metal_normal")));
					Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("BumpSize")), bTile ? 0.96f : bWall ? 2 : 0.8f);
					Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("BumpDepth")), bTile ? 0.8f : bWall ? 4 : 10);
					Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Relief")), bTile ? 0.25f : bWall ? 2.2f : 0.3f);
				}
			}
			if (bShell)
			{
				// 烤漆只要很淡的起伏，太深會像砂紙
				Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("BumpDepth")), Name == TEXT("M_Bike_White") ? 0.3f : Name == TEXT("M_Bike_Steel") ? 0.6f : 4);
			}
			double Rough = 0;
			if ((Name.StartsWith(TEXT("M_Bike")) || Name.StartsWith(TEXT("M_Paint")) || Name.StartsWith(TEXT("M_Cloth")) || Name.StartsWith(TEXT("M_Rider")) || Name.StartsWith(TEXT("M_Town"))) && Surface->TryGetNumberField(TEXT("roughnessFactor"), Rough))
			{
				Instance->SetScalarParameterValueEditorOnly(FMaterialParameterInfo(TEXT("Rough")), Rough);
			}
		}
		Instance->PostEditChange();
		Save(Instance);
		return Materials.Add(Key, Instance);
	}

	void Mesh(const FString& Name, const TArray<FString>& Files, bool bCollide)
	{
		UStaticMesh* Out = Make<UStaticMesh>(TEXT("Mesh/") + Name);
		Out->SetNumSourceModels(Files.Num());
		Out->SetAutoComputeLODScreenSize(false);
		TArray<int32> Triangles;
		TArray<TArray<int32>> Uses;  // 每一級各區塊用第幾個材質
		for (int32 Lod = 0; Lod < Files.Num(); Lod++)
		{
			const FGlb Glb(Dir / TEXT("mesh") / Files[Lod] + TEXT(".glb"));
			FMeshDescription* Description = Out->CreateMeshDescription(Lod);
			FStaticMeshAttributes Attributes(*Description);
			Attributes.Register();
			auto Positions = Attributes.GetVertexPositions();
			auto Normals = Attributes.GetVertexInstanceNormals();
			auto Uvs = Attributes.GetVertexInstanceUVs();
			auto Slots = Attributes.GetPolygonGroupMaterialSlotNames();
			TArray<int32>& Use = Uses.AddDefaulted_GetRef();
			TMap<FName, FPolygonGroupID> Groups;  // 同材質分成多塊時併成一組，否則後面的會變成預設材質
			for (const TSharedPtr<FJsonValue>& Value : Glb.Entry(TEXT("meshes"), 0)->GetArrayField(TEXT("primitives")))
			{
				const TSharedPtr<FJsonObject> Item = Value->AsObject();
				const TSharedPtr<FJsonObject> Data = Item->GetObjectField(TEXT("attributes"));
				const TArray<FVector3f> P = Glb.Read<FVector3f>(Whole(Data, TEXT("POSITION")), 5126);
				const TArray<FVector3f> V = Glb.Read<FVector3f>(Whole(Data, TEXT("NORMAL")), 5126);
				TArray<FVector2f> T;
				if (Data->HasField(TEXT("TEXCOORD_0")))
				{
					T = Glb.Read<FVector2f>(Whole(Data, TEXT("TEXCOORD_0")), 5126);
				}
				const TArray<uint16> I = Glb.Read<uint16>(Whole(Item, TEXT("indices")), 5123);
				UMaterialInterface* Surface = Material(Glb, Whole(Item, TEXT("material")));
				const FName Slot = Surface->GetFName();
				if (!Out->GetStaticMaterials().ContainsByPredicate([&](const FStaticMaterial& M) { return M.ImportedMaterialSlotName == Slot; }))
				{
					Out->GetStaticMaterials().Add(FStaticMaterial(Surface, Slot, Slot));
				}
				if (!Groups.Contains(Slot))
				{
					Slots[Groups.Add(Slot, Description->CreatePolygonGroup())] = Slot;
					Use.Add(Out->GetStaticMaterials().IndexOfByPredicate([&](const FStaticMaterial& M) { return M.ImportedMaterialSlotName == Slot; }));
				}
				const FPolygonGroupID Group = Groups[Slot];
				TArray<FVertexInstanceID> Corners;
				Corners.Reserve(P.Num());
				for (int32 K = 0; K < P.Num(); K++)
				{
					// GLB 為公尺、+X 東、+Y 上、−Z 北；UE 為公分、X 北、Y 東、Z 上
					const FVertexID Vertex = Description->CreateVertex();
					Positions[Vertex] = FVector3f(-P[K].Z, P[K].X, P[K].Y) * 100;
					const FVertexInstanceID Corner = Description->CreateVertexInstance(Vertex);
					Normals[Corner] = FVector3f(-V[K].Z, V[K].X, V[K].Y);
					Uvs.Set(Corner, 0, T.Num() ? T[K] : FVector2f(P[K].X, P[K].Z) * 0.1f);
					Corners.Add(Corner);
				}
				for (int32 K = 0; K + 2 < I.Num(); K += 3)
				{
					if (I[K] != I[K + 1] && I[K + 1] != I[K + 2] && I[K] != I[K + 2])
					{
						Description->CreateTriangle(Group, {Corners[I[K]], Corners[I[K + 1]], Corners[I[K + 2]]});
					}
				}
			}
			FStaticMeshSourceModel& Model = Out->GetSourceModel(Lod);
			Triangles.Add(Description->Triangles().Num());
			// 預設會改用近景模型自動減面，忽略專案做好的遠景模型
			Model.ReductionSettings.BaseLODModel = Lod;
			Model.ReductionSettings.PercentTriangles = 1;
			Model.ReductionSettings.PercentVertices = 1;
			Model.BuildSettings.bRecomputeNormals = false;
			Model.BuildSettings.bRecomputeTangents = true;
			Model.BuildSettings.bGenerateLightmapUVs = false;
			Model.BuildSettings.bUseFullPrecisionUVs = true;
			Model.ScreenSize.Default = Lod == 0 ? 1.0f : Lod == 1 ? 0.25f : 0.08f;
			Out->CommitMeshDescription(Lod);
			// 沒有指定時，引擎讓遠的幾級沿用第 0 級同順位的材質，遠景的葉簇會套到近景的葉片貼圖
			for (int32 K = 0; K < Use.Num(); K++)
			{
				Out->GetSectionInfoMap().Set(Lod, K, FMeshSectionInfo(Use[K]));
				Out->GetOriginalSectionInfoMap().Set(Lod, K, FMeshSectionInfo(Use[K]));
			}
		}
		Out->CreateBodySetup();
		Out->GetBodySetup()->CollisionTraceFlag = bCollide ? CTF_UseComplexAsSimple : CTF_UseSimpleAsComplex;
		Out->Build(true);
		Out->PostEditChange();
		FAssetCompilingManager::Get().FinishAllCompilation();
		Need(Out->GetNumLODs() == Files.Num(), TEXT("模型建立失敗 ") + Name);
		for (int32 Lod = 0; Lod < Files.Num(); Lod++)
		{
			// 引擎會去掉過細的面，極小的遠景模型以面數而不是比例判斷
			Need(Out->GetNumTriangles(Lod) > FMath::Min(Triangles[Lod] * 0.9, Triangles[Lod] - 13.0) && Out->GetNumTriangles(Lod) > 0 && Out->GetNumTriangles(Lod) <= Triangles[Lod], FString::Printf(TEXT("%s 第 %d 級面數不符 %d %d"), *Name, Lod, Out->GetNumTriangles(Lod), Triangles[Lod]));
			const auto& Sections = Out->GetRenderData()->LODResources[Lod].Sections;
			for (int32 K = 0; K < Sections.Num() && Sections.Num() == Uses[Lod].Num(); K++)
			{
				Need(Sections[K].MaterialIndex == Uses[Lod][K], FString::Printf(TEXT("%s 第 %d 級第 %d 塊的材質是 %d，應為 %d"), *Name, Lod, K, Sections[K].MaterialIndex, Uses[Lod][K]));
			}
		}
		Save(Out);
		Meshes.Add(Name, Out);
	}

	/** 分批匯入時，模型由先前的程序存檔，這裡再讀回來。 */
	UStaticMesh* Find(const FString& Name)
	{
		if (UStaticMesh** Found = Meshes.Find(Name))
		{
			return *Found;
		}
		UStaticMesh* Out = LoadObject<UStaticMesh>(nullptr, *FString::Printf(TEXT("%s/Mesh/%s.%s"), Root, *Name, *Name));
		Need(Out != nullptr, TEXT("缺少模型 ") + Name);
		return Meshes.Add(Name, Out);
	}

	AStaticMeshActor* Put(UWorld* World, const FString& Name, const FVector& At, bool bCollide, bool bShadow)
	{
		AStaticMeshActor* Actor = World->SpawnActor<AStaticMeshActor>(At, FRotator::ZeroRotator);
		UStaticMeshComponent* Component = Actor->GetStaticMeshComponent();
		Component->SetStaticMesh(Find(Name));
		Component->SetCollisionProfileName(bCollide ? TEXT("BlockAll") : TEXT("NoCollision"));
		Component->SetCastShadow(bShadow);
		Actor->SetActorLabel(Name);
		return Actor;
	}

	void SaveWorld(UWorld* World, const FString& Name)
	{
		FAssetCompilingManager::Get().FinishAllCompilation();
		Need(UEditorLoadingAndSavingUtils::SaveMap(World, FString(Root) / Name), TEXT("無法儲存關卡 ") + Name);
	}

	void Tile(const TSharedPtr<FJsonObject>& Item)
	{
		const FString Name = Item->GetStringField(TEXT("tile"));
		const double Began = FPlatformTime::Seconds();
		UWorld* World = UEditorLoadingAndSavingUtils::NewBlankMap(false);
		const FVector Corner(Item->GetNumberField(TEXT("x_cm")), Item->GetNumberField(TEXT("y_cm")), 0);
		TArray<uint8> Bytes;
		Need(FFileHelper::LoadFileToArray(Bytes, *(Dir / Name + TEXT(".r16"))) && Bytes.Num() == N * N * 2, Name);
		TArray<uint16> Heights;
		Heights.SetNumUninitialized(N * N);
		FMemory::Memcpy(Heights.GetData(), Bytes.GetData(), Bytes.Num());

		ALandscape* Land = World->SpawnActor<ALandscape>(Corner + FVector(0, 0, Item->GetNumberField(TEXT("z_cm"))), FRotator::ZeroRotator);
		Land->SetActorScale3D(FVector(100000.0 / (N - 1), 100000.0 / (N - 1), Item->GetNumberField(TEXT("z_scale"))));
		Land->LandscapeMaterial = Ground;
		Land->LODGroupKey = 1;  // 相鄰格一起算細節層級，邊界才不會有縫
		Land->bUsedForNavigation = false;
		Land->bCastFarShadow = true;
		Land->LOD0ScreenSize = 0.25f;  // 約 300 m 內維持最細，路邊不跳動
		Land->ScalableLOD0ScreenSize = 0.25f;
		TMap<FGuid, TArray<uint16>> Data;
		Data.Add(FGuid(), Heights);
		TMap<FGuid, TArray<FLandscapeImportLayerInfo>> Paint;
		TArray<FLandscapeImportLayerInfo>& Painted = Paint.Add(FGuid());
		for (const TSharedPtr<FJsonValue>& Value : Item->GetArrayField(TEXT("layers")))
		{
			FLandscapeImportLayerInfo One(FName(Value->AsString()));
			One.LayerInfo = Layer(Value->AsString());
			Need(FFileHelper::LoadFileToArray(One.LayerData, *(Dir / Name + TEXT(".") + Value->AsString())) && One.LayerData.Num() == N * N, Name + TEXT(" 分布圖"));
			Painted.Add(One);
		}
		TArray<uint8> Hole;
		if (Whole(Item, TEXT("holes")) > 0)
		{
			Need(FFileHelper::LoadFileToArray(Hole, *(Dir / Name + TEXT(".hole"))) && Hole.Num() == N * N, Name + TEXT(" 挖空資料"));
			Land->LandscapeHoleMaterial = Holed;
			FLandscapeImportLayerInfo Open(ALandscapeProxy::VisibilityLayer->GetLayerName());
			Open.LayerInfo = ALandscapeProxy::VisibilityLayer;
			Open.LayerData = Hole;
			Painted.Add(Open);
		}
		Land->Import(FGuid::NewGuid(), 0, 0, N - 1, N - 1, 2, 63, Data, nullptr, Paint, ELandscapeImportAlphamapType::Additive, {});
		Land->RegisterAllComponents();
		Land->PostEditChange();
		FAssetCompilingManager::Get().FinishAllCompilation();
		Land->ForceUpdateLayersContent();
		TArray<uint16> Back;
		Back.SetNumZeroed(N * N);
		{
			FLandscapeEditDataInterface Edit(Land->GetLandscapeInfo(), false);
			Edit.GetHeightDataFast(0, 0, N - 1, N - 1, Back.GetData(), N);
			if (Hole.Num())
			{
				TArray<uint8> Read;
				Read.SetNumZeroed(N * N);
				Edit.GetWeightDataFast(ALandscapeProxy::VisibilityLayer, 0, 0, N - 1, N - 1, Read.GetData(), N);
				Need(Read == Hole, Name + TEXT(" 挖空讀回不符"));
			}
		}
		for (ULandscapeComponent* Part : Land->LandscapeComponents)
		{
			// 高度貼圖若分級串流，剛載入時的粗略高度會蓋住路面
			Part->GetHeightmap()->NeverStream = true;
			for (UTexture2D* Weight : Part->GetWeightmapTextures())
			{
				Weight->NeverStream = true;  // 草與樹依分布圖生成，等貼圖串流會長得太慢
			}
		}
		int32 Different = 0;
		for (int32 K = 0; K < Back.Num(); K++)
		{
			Different += Back[K] != Heights[K];
		}
		Need(Different == 0 && Land->LandscapeComponents.Num() == 64, FString::Printf(TEXT("%s 地形讀回不符 %d"), *Name, Different));

		for (const TSharedPtr<FJsonValue>& Value : Item->GetArrayField(TEXT("meshes")))
		{
			Put(World, Value->AsString(), Corner, true, !Value->AsString().StartsWith(TEXT("road_")));  // 路面不投影
		}
		int32 Count = 0;
		const TSharedPtr<FJsonObject> Objects = ReadJson(Dir / Name + TEXT(".objects.json"));
		for (const auto& Pair : Objects->Values)
		{
			const FString Kind(*Pair.Key);
			AActor* Actor = World->SpawnActor<AActor>();
			auto* Many = NewObject<UHierarchicalInstancedStaticMeshComponent>(Actor, TEXT("Many"));
			Many->SetMobility(EComponentMobility::Static);
			Actor->SetRootComponent(Many);
			Actor->AddInstanceComponent(Many);
			Many->SetWorldLocation(Corner);
			Many->SetStaticMesh(Find(Kind));
			Many->SetCollisionProfileName(TEXT("NoCollision"));
			Many->SetCullDistances(60000, 80000);
			Many->RegisterComponent();
			Actor->SetActorLabel(Kind);
			TArray<FTransform> Places;
			for (const TSharedPtr<FJsonValue>& One : Pair.Value->AsArray())
			{
				const TArray<TSharedPtr<FJsonValue>>& V = One->AsArray();
				// 方位角由北順時針，與 UE 的 yaw（X 北、Y 東）同向
				Places.Add(FTransform(FRotator(0, V[3]->AsNumber(), 0), FVector(V[1]->AsNumber(), V[0]->AsNumber(), V[2]->AsNumber()) * 100, FVector(V[4]->AsNumber())));
			}
			Count += Places.Num();
			Many->AddInstances(Places, false);
			Many->BuildTreeIfOutdated(false, true);
			Need(Many->GetInstanceCount() == Places.Num(), TEXT("物件數不符 ") + Kind);
		}
		Need(Count == Whole(Item, TEXT("objects")), TEXT("物件總數不符 ") + Name);
		SaveWorld(World, TEXT("Tiles/") + Name);
		UE_LOG(LogTirImport, Display, TEXT("TIR tile %s objects=%d seconds=%.1f"), *Name, Count, FPlatformTime::Seconds() - Began);
	}

	/** 用外掛自己的工廠建立，材質、波浪與遠景水面都用它的預設值。Area 為水域中心與邊長。 */
	void MakeSea(UWorld* World, const TArray<TSharedPtr<FJsonValue>>& Area)
	{
		const FTransform At(FVector(Area[0]->AsNumber(), Area[1]->AsNumber(), 0));
		auto Create = [&](const TCHAR* Name) -> AActor*
		{
			UClass* Class = FindObject<UClass>(nullptr, *(FString(TEXT("/Script/WaterEditor.")) + Name));
			Need(Class != nullptr, FString(TEXT("找不到 ")) + Name);
			AActor* Actor = NewObject<UActorFactory>(GetTransientPackage(), Class)->CreateActor(nullptr, World->PersistentLevel, At);
			Need(Actor != nullptr, FString(TEXT("無法建立 ")) + Name);
			return Actor;
		};
		auto* Zone = CastChecked<AWaterZone>(Create(TEXT("WaterZoneActorFactory")));
		Zone->SetZoneExtent(FVector2D(Area[2]->AsNumber()));
		FStructProperty* Size = FindFProperty<FStructProperty>(AWaterZone::StaticClass(), TEXT("RenderTargetResolution"));
		*Size->ContainerPtrToValuePtr<FIntPoint>(Zone) = FIntPoint(2048);
		auto* Ocean = CastChecked<AWaterBodyOcean>(Create(TEXT("WaterBodyOceanActorFactory")));
		// 曲線圍起來的是陸地，縮在島中央即可，水面在地形底下的部分看不到
		TArray<FVector> Points = {FVector(-20000, -20000, 0), FVector(-20000, 20000, 0), FVector(20000, 20000, 0), FVector(20000, -20000, 0)};
		Ocean->GetWaterSpline()->SetSplinePoints(Points, ESplineCoordinateSpace::Local, true);
		auto* Body = CastChecked<UWaterBodyOceanComponent>(Ocean->GetWaterBodyComponent());
		Body->bAffectsLandscape = false;
		Body->UpdateWaterZones(true);
		Body->FillWaterZoneWithOcean();
		FOnWaterBodyChangedParams Changed;
		Changed.bShapeOrPositionChanged = true;
		Body->UpdateAll(Changed);
		Need(Body->GetWaterZone() == Zone && Body->GetWaterMaterial(), TEXT("海沒有接上水域"));
		UE_LOG(LogTirImport, Display, TEXT("TIR sea material=%s far=%s extent=%.0f"), *GetNameSafe(Body->GetWaterMaterial()), *GetNameSafe(Zone->GetWaterMeshComponent()->FarDistanceMaterial), Zone->GetWaterMeshComponent()->FarDistanceMeshExtent);
	}

	void MainWorld(const TSharedPtr<FJsonObject>& Plan)
	{
		UWorld* World = UEditorLoadingAndSavingUtils::NewBlankMap(false);
		auto* Sun = World->SpawnActor<ADirectionalLight>(FVector::ZeroVector, FRotator(-9, 262, 0));
		auto* Light = CastChecked<UDirectionalLightComponent>(Sun->GetLightComponent());
		Light->SetMobility(EComponentMobility::Movable);
		Light->SetIntensity(8);
		Light->SetAtmosphereSunLight(true);
		Light->DynamicShadowDistanceMovableLight = 25000;
		Light->DynamicShadowCascades = 4;
		Light->FarShadowCascadeCount = 2;
		Light->FarShadowDistance = 300000;
		World->SpawnActor<ASkyAtmosphere>();
		auto* Cloud = World->SpawnActor<AVolumetricCloud>();
		auto* CloudPart = Cloud->FindComponentByClass<UVolumetricCloudComponent>();
		CloudPart->SetMaterial(LoadObject<UMaterialInterface>(nullptr, TEXT("/Engine/EngineSky/VolumetricClouds/m_SimpleVolumetricCloud_Inst.m_SimpleVolumetricCloud_Inst")));
		auto* Sky = World->SpawnActor<ASkyLight>();
		Sky->GetLightComponent()->SetMobility(EComponentMobility::Movable);
		Sky->GetLightComponent()->bRealTimeCapture = true;
		Sky->GetLightComponent()->SetIntensity(3);  // 沒有間接光，以較強的天光補陰影
		if (Plan->HasTypedField<EJson::Array>(TEXT("sea_cm")))
		{
			MakeSea(World, Plan->GetArrayField(TEXT("sea_cm")));
		}
		SaveWorld(World, TEXT("Main"));
	}

	TSharedPtr<FJsonObject> ReadPlan() const
	{
		const TSharedPtr<FJsonObject> Plan = ReadJson(Dir / TEXT("plan.json"));
		if (Only.Num())
		{
			TArray<TSharedPtr<FJsonValue>> Some = Plan->GetArrayField(TEXT("tiles"));
			Some.RemoveAll([this](const TSharedPtr<FJsonValue>& One) { return !Only.Contains(One->AsObject()->GetStringField(TEXT("tile"))); });
			Need(Some.Num() == Only.Num(), TEXT("-TirOnly 有不存在的格"));
			Plan->SetArrayField(TEXT("tiles"), Some);
		}
		return Plan;
	}

	/** 把整個資料夾歸到同一個編號，打包時才會成為獨立的檔案。 */
	void MakeLabel()
	{
		auto* Label = Make<UPrimaryAssetLabel>(TEXT("Label"));
		Label->bLabelAssetsInMyDirectory = true;
		Label->Rules.ChunkId = Chunk;
		Label->Rules.Priority = 10;
		Label->Rules.CookRule = EPrimaryAssetCookRule::AlwaysCook;
		Save(Label);
	}

	/** 一次做太多格會用盡顯示記憶體，所以由 Build.ps1 分批，每批一個程序。 */
	void RunTiles(int32 From, int32 Count)
	{
		const TSharedPtr<FJsonObject> Plan = ReadPlan();
		const TArray<TSharedPtr<FJsonValue>>& All = Plan->GetArrayField(TEXT("tiles"));
		Ground = LoadObject<UMaterial>(nullptr, *(FString(Root) / TEXT("Material/M_Ground.M_Ground")));
		Holed = LoadObject<UMaterial>(nullptr, *(FString(Root) / TEXT("Material/M_GroundHole.M_GroundHole")));
		Need(Ground && Holed, TEXT("先執行不含 -TirFrom 的步驟"));
		const int32 Until = FMath::Min(From + Count, All.Num());
		for (int32 K = From; K < Until; K++)
		{
			Tile(All[K]->AsObject());
			Meshes.Reset();
			CollectGarbage(RF_Standalone);
		}
		UE_LOG(LogTirImport, Display, TEXT("TIR import complete tiles=%d to %d"), From, Until);
	}

	/** sound.py 產生的 16 位元 WAV，once_ 開頭的只播一次，其餘是可無縫重播的循環音。 */
	void MakeSounds()
	{
		TArray<FString> Files;
		IFileManager::Get().FindFiles(Files, *(Dir / TEXT("sound/*.wav")), true, false);
		Need(Files.Num() > 0, TEXT("沒有聲音檔"));
		for (const FString& File : Files)
		{
			TArray<uint8> Bytes;
			FWaveModInfo Info;
			Need(FFileHelper::LoadFileToArray(Bytes, *(Dir / TEXT("sound") / File)) && Info.ReadWaveInfo(Bytes.GetData(), Bytes.Num()) && *Info.pBitsPerSample == 16, File);
			auto* Out = Make<USoundWave>(TEXT("Sound/") + FPaths::GetBaseFilename(File));
			Out->RawData.UpdatePayload(FSharedBuffer::Clone(Bytes.GetData(), Bytes.Num()), Out);
			const int32 Frames = Info.SampleDataSize / (2 * *Info.pChannels);
			Out->Duration = float(Frames) / *Info.pSamplesPerSec;
			Out->SetImportedSampleRate(*Info.pSamplesPerSec);
			Out->SetSampleRate(*Info.pSamplesPerSec);
			Out->NumChannels = *Info.pChannels;
			Out->TotalSamples = Frames;
			Out->bLooping = !File.StartsWith(TEXT("once_"));  // 鳥叫與車禍只播一次
			Out->InvalidateCompressedData(true);
			Out->PostImport();
			Out->PostEditChange();
			Save(Out);
		}
	}

	/** 摔倒用的騎士：模型、坐姿與布娃娃都用引擎的匯入與產生工具，這裡只指定各關節能彎多少。 */
	void MakeFall()
	{
		const FString File = Dir / TEXT("mesh/rider_fall.fbx");
		if (Chunk || !FPaths::FileExists(File))
		{
			return;
		}
		// 沿用同一位騎士的材質，不另外匯入
		if (IConsoleVariable* New = IConsoleManager::Get().FindConsoleVariable(TEXT("Interchange.FeatureFlags.Import.FBX")))
		{
			New->Set(false, ECVF_SetByCode);
		}
		UFbxFactory* Factory = NewObject<UFbxFactory>();
		UFbxImportUI* Look = NewObject<UFbxImportUI>(Factory);
		Look->bAutomatedImportShouldDetectType = false;
		Look->MeshTypeToImport = Look->OriginalImportType = FBXIT_SkeletalMesh;
		Look->bImportAsSkeletal = Look->bImportMesh = Look->bImportAnimations = true;
		Look->bImportMaterials = Look->bImportTextures = false;
		Look->bCreatePhysicsAsset = false;
		Look->SkeletalMeshImportData->NormalImportMethod = FBXNIM_ImportNormals;
		Look->SkeletalMeshImportData->bUseT0AsRefPose = false;
		Factory->ImportUI = Look;
		UAssetImportTask* Task = NewObject<UAssetImportTask>();
		Task->Filename = File;
		Task->DestinationPath = FString(Root) / TEXT("Fall");
		Task->DestinationName = TEXT("rider_fall");
		Task->bAutomated = Task->bReplaceExisting = true;
		Task->bAsync = Task->bSave = false;
		Task->Factory = Factory;
		Task->Options = Look;
		FModuleManager::LoadModuleChecked<FAssetToolsModule>(TEXT("AssetTools")).Get().ImportAssetTasks({Task});
		FAssetCompilingManager::Get().FinishAllCompilation();
		USkeletalMesh* Skin = LoadObject<USkeletalMesh>(nullptr, *(FString(Root) / TEXT("Fall/rider_fall.rider_fall")));
		UAnimSequence* Sit = LoadObject<UAnimSequence>(nullptr, *(FString(Root) / TEXT("Fall/rider_fall_Anim.rider_fall_Anim")));
		Need(Skin && Sit && Skin->GetSkeleton(), TEXT("無法匯入 rider_fall.fbx"));
		for (FSkeletalMaterial& One : Skin->GetMaterials())
		{
			// 材質的檔名後面會多一段，所以由來車的騎士身上找同一個
			for (const FStaticMaterial& Same : Find(TEXT("rider"))->GetStaticMaterials())
			{
				One.MaterialInterface = Same.MaterialSlotName.ToString().StartsWith(One.ImportedMaterialSlotName.ToString()) ? Same.MaterialInterface : One.MaterialInterface;
			}
			Need(One.MaterialInterface != nullptr, TEXT("騎士缺少材質 ") + One.ImportedMaterialSlotName.ToString());
			// 原本只給不會彎的模型用，要另外編譯給有骨架的模型
			UMaterial* Base = One.MaterialInterface->GetMaterial();
			if (!Base->GetUsageByFlag(MATUSAGE_SkeletalMesh))
			{
				Need(Base->SetMaterialUsage(MATUSAGE_SkeletalMesh), TEXT("材質不能用在騎士上 ") + Base->GetName());
				Save(Base);
			}
		}

		UPhysicsAsset* Bones = Make<UPhysicsAsset>(TEXT("Fall/rider_fall_Physics"));
		FPhysAssetCreateParams How;
		How.MinBoneSize = 4;
		How.bDisableCollisionsByDefault = false;
		FText Why;
		Need(FPhysicsAssetUtils::CreateFromSkeletalMesh(Bones, Skin, How, Why, true, false), TEXT("無法產生布娃娃 ") + Why.ToString());

		// 站姿下各骨頭的位置。右、上、前由兩側的大腿與地面決定，不必管匯入時的座標
		const FReferenceSkeleton& Rig = Skin->GetRefSkeleton();
		TArray<FTransform> Pose = Rig.GetRefBonePose();
		for (int32 K = 0; K < Pose.Num(); K++)
		{
			const int32 Up = Rig.GetParentIndex(K);
			Pose[K] = Up == INDEX_NONE ? Pose[K] : Pose[K] * Pose[Up];
		}
		auto Bone = [&](const FString& Name) { const int32 K = Rig.FindBoneIndex(*Name); Need(K != INDEX_NONE, TEXT("騎士缺少骨頭 ") + Name); return Pose[K]; };
		const FVector Right = (Bone(TEXT("thigh_r")).GetLocation() - Bone(TEXT("thigh_l")).GetLocation()).GetSafeNormal();
		const FVector Up = FVector::UpVector, Ahead = FVector::CrossProduct(Right, Up);
		struct FJoint
		{
			const TCHAR* Name;
			const TCHAR* Tip;  // 骨頭朝向這一節，空的就取往上或往前
			double Bend;       // 活動範圍的中心，從站姿往前彎幾度，負數往後
			float Swing1, Swing2, Twist;
			float Mass;
		};
		const FJoint Joints[] = {
			{TEXT("spine_02"), TEXT("spine_04"), 12, 28, 18, 18, 18}, {TEXT("spine_04"), TEXT("neck_01"), 6, 18, 14, 18, 15}, {TEXT("neck_01"), TEXT("head"), 8, 26, 22, 30, 2}, {TEXT("head"), nullptr, 0, 22, 18, 22, 6},
			{TEXT("upperarm"), TEXT("lowerarm"), 45, 85, 60, 40, 2.2f}, {TEXT("lowerarm"), TEXT("hand"), 55, 62, 4, 20, 1.3f}, {TEXT("hand"), nullptr, 0, 40, 20, 10, 0.5f},
			{TEXT("thigh"), TEXT("calf"), 45, 62, 32, 20, 7}, {TEXT("calf"), TEXT("foot"), -66, 66, 4, 6, 3}, {TEXT("foot"), nullptr, 0, 28, 12, 10, 1}};
		int32 Set = 0;
		for (UPhysicsConstraintTemplate* One : Bones->ConstraintSetup)
		{
			FConstraintInstance& Tie = One->DefaultInstance;
			const FString Name = Tie.JointName.ToString();
			const FString Side = Name.EndsWith(TEXT("_l")) ? TEXT("_l") : Name.EndsWith(TEXT("_r")) ? TEXT("_r") : TEXT("");
			const FJoint* Joint = Algo::FindByPredicate(Joints, [&](const FJoint& J) { return Name == FString(J.Name) + (Side.IsEmpty() ? TEXT("") : *Side); });
			if (!Joint)
			{
				continue;
			}
			const FTransform Child = Bone(Name), Parent = Bone(Tie.ConstraintBone2.ToString());
			const bool bFoot = Name.StartsWith(TEXT("foot")), bHand = Name.StartsWith(TEXT("hand"));
			const FVector Along = Joint->Tip ? (Bone(FString(Joint->Tip) + (FString(Joint->Tip).Contains(TEXT("spine")) || FString(Joint->Tip) == TEXT("neck_01") || FString(Joint->Tip) == TEXT("head") ? TEXT("") : *Side)).GetLocation() - Child.GetLocation()).GetSafeNormal()
				: bFoot ? Ahead : bHand ? (Child.GetLocation() - Bone(TEXT("lowerarm") + Side).GetLocation()).GetSafeNormal() : Up;
			// 往前彎就是朝 Ahead 轉。轉軸與骨頭、轉的方向都垂直
			const FVector Hinge = FVector::CrossProduct(Along, bFoot ? Up : Ahead).GetSafeNormal();
			const FVector Middle = FQuat(Hinge, FMath::DegreesToRadians(Joint->Bend)).RotateVector(Along);
			auto Frame = [&](EConstraintFrame::Type Which, const FTransform& Of, const FVector& Primary)
			{
				Tie.SetRefPosition(Which, Of.InverseTransformPosition(Child.GetLocation()));
				Tie.SetRefOrientation(Which, Of.InverseTransformVectorNoScale(Primary), Of.InverseTransformVectorNoScale(FVector::CrossProduct(Hinge, Primary)));
			};
			Frame(EConstraintFrame::Frame1, Child, Along);
			Frame(EConstraintFrame::Frame2, Parent, Middle);
			Tie.SetAngularSwing1Limit(ACM_Limited, Joint->Swing1);
			Tie.SetAngularSwing2Limit(ACM_Limited, Joint->Swing2);
			Tie.SetAngularTwistLimit(ACM_Limited, Joint->Twist);
			Tie.SetDisableCollision(true);
			// 關節有一點阻力，才像人而不是繩子
			Tie.SetAngularDriveMode(EAngularDriveMode::SLERP);
			Tie.SetAngularVelocityDriveSLERP(true);
			Tie.SetAngularDriveParams(0, 6, 0);
			One->SetDefaultProfile(Tie);
			Set++;
		}
		TArray<FString> Made;
		for (USkeletalBodySetup* One : Bones->SkeletalBodySetups)
		{
			const FString Name = One->BoneName.ToString();
			const FJoint* Joint = Algo::FindByPredicate(Joints, [&](const FJoint& J) { return Name == J.Name || Name == FString(J.Name) + TEXT("_l") || Name == FString(J.Name) + TEXT("_r"); });
			One->DefaultInstance.SetMassOverride(Joint ? Joint->Mass : 15);
			One->DefaultInstance.LinearDamping = 0.02f;
			One->DefaultInstance.AngularDamping = 0.6f;
			Made.Add(Name);
		}
		Need(Set == 16 && Bones->SkeletalBodySetups.Num() == 17, FString::Printf(TEXT("布娃娃的關節不齊：%d 個關節，%s"), Set, *FString::Join(Made, TEXT(" "))));
		// 相隔兩節的也不互相推擠，坐姿時大腿與身體本來就貼在一起
		for (int32 A = 0; A < Bones->SkeletalBodySetups.Num(); A++)
		{
			for (int32 B = A + 1; B < Bones->SkeletalBodySetups.Num(); B++)
			{
				auto Above = [&](int32 K) { return Rig.GetParentIndex(Rig.FindBoneIndex(Bones->SkeletalBodySetups[K]->BoneName)); };
				const int32 I = Rig.FindBoneIndex(Bones->SkeletalBodySetups[A]->BoneName), J = Rig.FindBoneIndex(Bones->SkeletalBodySetups[B]->BoneName);
				const int32 Pa = Above(A), Pb = Above(B);
				if (Pa == J || Pb == I || Pa == Pb || (Pa != INDEX_NONE && Rig.GetParentIndex(Pa) == J) || (Pb != INDEX_NONE && Rig.GetParentIndex(Pb) == I))
				{
					Bones->DisableCollision(A, B);
				}
			}
		}
		Bones->UpdateBodySetupIndexMap();
		Bones->UpdateBoundsBodiesArray();
		Skin->SetPhysicsAsset(Bones);
		Bones->SetPreviewMesh(Skin);
		Skin->PostEditChange();
		FAssetCompilingManager::Get().FinishAllCompilation();
		Save(Skin->GetSkeleton());
		Save(Sit);
		Save(Bones);
		Save(Skin);
		UE_LOG(LogTirImport, Display, TEXT("TIR fall bodies=%d joints=%d right=%s ahead=%s"), Bones->SkeletalBodySetups.Num(), Set, *Right.ToString(), *Ahead.ToString());
	}

	void RunAssets()
	{
		const TSharedPtr<FJsonObject> Plan = ReadPlan();
		if (!Chunk)
		{
			MakeSounds();
		}
		MakeMaterials();
		if (!Chunk)
		{
			MakeWeather();
		}
		MakeGrowth();
		Ground = MakeGround(TEXT("Material/M_Ground"), true, false);
		Holed = MakeGround(TEXT("Material/M_GroundHole"), true, true);
		for (const TCHAR* Name : {TEXT("bike"), TEXT("bike_needle"), TEXT("bike_glass"), TEXT("bike_body")})
		{
			Mesh(Name, {Name}, false);
		}
		if (FPaths::FileExists(Dir / TEXT("mesh/bike_arms.glb")))  // 用引擎的人體模型另外製作，沒有做就不顯示
		{
			Mesh(TEXT("bike_arms"), {TEXT("bike_arms")}, false);
		}
		const TArray<TSharedPtr<FJsonValue>>* Seats = nullptr;
		if (Plan->TryGetArrayField(TEXT("seats"), Seats))  // 可以切換的其他車
		{
			for (const TSharedPtr<FJsonValue>& One : *Seats)
			{
				const FString Seat = One->AsObject()->GetStringField(TEXT("mesh"));
				for (const TCHAR* Part : {TEXT(""), TEXT("_wheel"), TEXT("_needle"), TEXT("_glass"), TEXT("_arms")})
				{
					Mesh(Seat + Part, {Seat + Part}, false);
				}
			}
		}
		for (const auto& Pair : Plan->GetObjectField(TEXT("assets"))->Values)
		{
			const FString Kind(*Pair.Key);
			if (Meshes.Contains(Kind))
			{
				continue;
			}
			TArray<FString> Files;
			for (int32 K = 0; K < Whole(Pair.Value->AsObject(), TEXT("lods")); K++)
			{
				Files.Add(FString::Printf(TEXT("%s_lod%d"), *Kind, K));
			}
			Mesh(Kind, Files, false);
		}
		MakeFall();
		for (const TSharedPtr<FJsonValue>& Value : Plan->GetArrayField(TEXT("far")))
		{
			const FString Name = Value->AsObject()->GetStringField(TEXT("mesh"));
			Mesh(Name, {Name}, false);
		}
		for (const TSharedPtr<FJsonValue>& Value : Plan->GetArrayField(TEXT("tiles")))
		{
			const FString Near = TEXT("near_") + Value->AsObject()->GetStringField(TEXT("tile"));
			Mesh(Near, {Near}, false);
			for (const TSharedPtr<FJsonValue>& One : Value->AsObject()->GetArrayField(TEXT("meshes")))
			{
				Mesh(One->AsString(), {One->AsString()}, true);
			}
		}
		if (GShaderCompilingManager)
		{
			GShaderCompilingManager->FinishAllCompilation();
		}
		if (Chunk)
		{
			MakeLabel();
		}
		else
		{
			MainWorld(Plan);
		}
		UE_LOG(LogTirImport, Display, TEXT("TIR import complete meshes=%d"), Meshes.Num());
	}
};
}

int32 UTirImportCommandlet::Main(const FString& Params)
{
	TirImport::FImporter Importer;
	TirImport::Need(FParse::Value(*Params, TEXT("TirData="), Importer.Dir), TEXT("需要 -TirData="));
	FString Only;
	if (FParse::Value(*Params, TEXT("TirChunk="), Importer.Chunk))
	{
		static const FString Name = FString::Printf(TEXT("/Game/Map%d"), Importer.Chunk);
		TirImport::Root = *Name;
		TirImport::Need(FParse::Value(*Params, TEXT("TirOnly="), Only) && Only.ParseIntoArray(Importer.Only, TEXT("+")) > 0, TEXT("需要 -TirOnly="));
	}
	if (FParse::Param(*Params, TEXT("TirFall")))  // 只補做摔倒用的騎士，其他模型都已匯入
	{
		Importer.MakeFall();
		UE_LOG(LogTirImport, Display, TEXT("TIR import complete fall"));
		return 0;
	}
	int32 From = 0;
	int32 Count = 0;
	if (FParse::Param(*Params, TEXT("TirWeather")))  // 只重做天氣的材質，不動地圖
	{
		Importer.MakeWeather();
		UE_LOG(LogTirImport, Display, TEXT("TIR import complete weather"));
		return 0;
	}
	if (FParse::Value(*Params, TEXT("TirFrom="), From) && FParse::Value(*Params, TEXT("TirCount="), Count))
	{
		Importer.RunTiles(From, Count);
	}
	else
	{
		Importer.RunAssets();
	}
	return 0;
}
