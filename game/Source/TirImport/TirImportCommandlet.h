#pragma once

#include "Commandlets/Commandlet.h"
#include "TirImportCommandlet.generated.h"

/** 讀取 tools/Game/export.py 的輸出，產生 /Game/Map 底下的模型、每格一張的關卡與主關卡。 */
UCLASS()
class UTirImportCommandlet : public UCommandlet
{
	GENERATED_BODY()

public:
	virtual int32 Main(const FString& Params) override;
};
