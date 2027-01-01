from typing import Annotated

from fastapi import APIRouter, Depends

from spend_memory.api.contracts import LocalDataConfirmation, LocalDataResponse
from spend_memory.api.dependencies import LocalDataService, get_local_data_service
from spend_memory.api.errors import ApiError
from spend_memory.local_refresh import LocalRefreshError

router = APIRouter()


@router.post("/demo/reset", response_model=LocalDataResponse)
def reset_demo(
    service: Annotated[LocalDataService, Depends(get_local_data_service)],
) -> LocalDataResponse:
    try:
        service.reset_demo()
    except LocalRefreshError:
        raise ApiError(
            "local_refresh_failed",
            "Synthetic demo data was saved, but local activity could not be refreshed.",
            503,
        ) from None
    except ValueError as error:
        if str(error) == "demo_quality_check_failed":
            raise ApiError(
                "demo_quality_check_failed",
                "The synthetic demo did not meet its insight quality checks.",
                503,
            ) from None
        raise ApiError(
            "non_demo_imports_present",
            "Demo reset is unavailable while local imports are present.",
            409,
        ) from None
    return LocalDataResponse(status="reset")


@router.delete("/demo", response_model=LocalDataResponse)
def clear_demo(
    service: Annotated[LocalDataService, Depends(get_local_data_service)],
) -> LocalDataResponse:
    try:
        service.clear_demo()
    except ValueError as error:
        if str(error) == "non_demo_imports_present":
            raise ApiError(
                "non_demo_imports_present",
                "This workspace holds imported statements, so nothing was deleted.",
                409,
            ) from None
        raise ApiError(
            "unsafe_local_data_path",
            "Local data could not be deleted safely.",
            409,
        ) from None
    return LocalDataResponse(status="deleted")


@router.delete("/local-data", response_model=LocalDataResponse)
def delete_local_data(
    request: LocalDataConfirmation,
    service: Annotated[LocalDataService, Depends(get_local_data_service)],
) -> LocalDataResponse:
    try:
        service.delete()
    except ValueError:
        raise ApiError(
            "unsafe_local_data_path",
            "Local data could not be deleted safely.",
            409,
        ) from None
    return LocalDataResponse(status="deleted")
