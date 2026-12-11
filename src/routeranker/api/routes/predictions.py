"""FastAPI routes for Milestone 4.3 travel-time prediction and traffic model status/training."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    ArrivalPredictionResponse,
    DemandForecastResponse,
    DemandModelStatusResponse,
    DemandModelTrainRequest,
    StopETAResponseItem,
    TrafficModelStatusResponse,
    TrafficModelTrainRequest,
    TravelTimePredictionResponse,
)
from routeranker.api.services.application_service import ApplicationService
from routeranker.models.demand import DemandTarget

router = APIRouter(prefix="/predictions", tags=["predictions"])


@router.get("/travel-time", response_model=TravelTimePredictionResponse)
def get_predicted_travel_time(
    segment_id: str = Query(..., min_length=1),
    segment_length_m: float = Query(..., gt=0.0),
    horizon_minutes: int = Query(15, ge=5, le=120),
    svc: ApplicationService = Depends(get_app_service),
):
    pred = svc.forecast_service.predict_travel_time(
        segment_id=segment_id,
        segment_length_m=segment_length_m,
        horizon_minutes=horizon_minutes,
    )
    return TravelTimePredictionResponse(
        segment_id=pred.segment_id,
        segment_length_m=pred.segment_length_m,
        predicted_speed_kmh=pred.predicted_speed_kmh,
        predicted_speed_mps=pred.predicted_speed_mps,
        predicted_travel_time_sec=pred.predicted_travel_time_sec,
        forecast_horizon_minutes=pred.forecast_horizon_minutes,
        prediction_timestamp_utc=pred.prediction_timestamp_utc.isoformat(),
        model_version=pred.model_version,
        data_source=pred.data_source,
        data_mode=pred.data_mode.value,
        training_period_utc=pred.training_period_utc,
        prediction_status=pred.prediction_status.value,
        confidence_note=pred.confidence_note,
        data_freshness_sec=pred.data_freshness_sec,
        quality_flag=pred.quality_flag.value,
        reason=pred.reason,
    )


@router.get("/models/status", response_model=TrafficModelStatusResponse)
def get_prediction_models_status(svc: ApplicationService = Depends(get_app_service)):
    st = svc.forecast_service.get_model_status()
    return TrafficModelStatusResponse(**st)


@router.post("/models/train", response_model=TrafficModelStatusResponse)
def train_prediction_models(
    req: TrafficModelTrainRequest,
    svc: ApplicationService = Depends(get_app_service),
):
    if req.dataset_filename is None:
        # Attempt training on already-loaded historical records; returns INSUFFICIENT_TRAINING_DATA if empty
        svc.forecast_service.train_from_records(
            records=svc.forecast_service.historical_records,
            dataset_fingerprint=svc.forecast_service.dataset_fingerprint or "empty",
            model_version=req.model_version,
        )
        return TrafficModelStatusResponse(**svc.forecast_service.get_model_status())

    try:
        svc.forecast_service.train_from_safe_filename(
            filename=req.dataset_filename,
            model_version=req.model_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return TrafficModelStatusResponse(**svc.forecast_service.get_model_status())


def _to_demand_resp(fc) -> DemandForecastResponse:
    return DemandForecastResponse(
        forecast_id=fc.forecast_id,
        route_id=fc.route_id,
        stop_id=fc.stop_id,
        target_field=fc.target_field,
        forecast_horizon_minutes=fc.forecast_horizon_minutes,
        predicted_value=fc.predicted_value,
        model_version=fc.model_version,
        dataset_fingerprint=fc.dataset_fingerprint,
        data_source=fc.data_source,
        data_mode=fc.data_mode.value,
        quality_flag=fc.quality_flag.value,
        prediction_timestamp_utc=fc.prediction_timestamp_utc.isoformat(),
        training_period_utc=fc.training_period_utc,
        confidence_note=fc.confidence_note,
    )


@router.get("/demand", response_model=DemandForecastResponse)
def get_demand_forecast(
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    fc = svc.demand_service.forecast(
        route_id=route_id,
        stop_id=stop_id,
        target=target,
        horizon_minutes=horizon_minutes,
    )
    return _to_demand_resp(fc)


@router.get("/demand/routes/{route_id}", response_model=DemandForecastResponse)
def get_route_demand_forecast(
    route_id: str,
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return _to_demand_resp(
        svc.demand_service.forecast(route_id=route_id, target=target, horizon_minutes=horizon_minutes)
    )


@router.get("/demand/stops/{stop_id}", response_model=DemandForecastResponse)
def get_stop_demand_forecast(
    stop_id: str,
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return _to_demand_resp(
        svc.demand_service.forecast(stop_id=stop_id, target=target, horizon_minutes=horizon_minutes)
    )


@router.get("/demand/models/status", response_model=DemandModelStatusResponse)
def get_demand_models_status(
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target))


@router.post("/demand/models/train", response_model=DemandModelStatusResponse)
def train_demand_models(
    req: DemandModelTrainRequest,
    svc: ApplicationService = Depends(get_app_service),
):
    target_enum = DemandTarget(req.target)
    if req.dataset_filename is None:
        svc.demand_service.train_from_records(
            records=svc.demand_service.historical_records,
            dataset_fingerprint=svc.demand_service.dataset_fingerprint or "empty",
            target=target_enum,
            model_version=req.model_version,
        )
        return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target_enum))

    try:
        svc.demand_service.train_from_safe_filename(
            filename=req.dataset_filename,
            target=target_enum,
            model_version=req.model_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target_enum))


def _to_eta_item(eta) -> StopETAResponseItem:
    return StopETAResponseItem(
        vehicle_id=eta.vehicle_id,
        route_id=eta.route_id,
        trip_id=eta.trip_id,
        stop_id=eta.stop_id,
        stop_name=eta.stop_name,
        predicted_arrival_utc=eta.predicted_arrival_utc.isoformat() if eta.predicted_arrival_utc else None,
        remaining_travel_time_sec=eta.remaining_travel_time_sec,
        prediction_timestamp_utc=eta.prediction_timestamp_utc.isoformat(),
        forecast_horizon_minutes=eta.forecast_horizon_minutes,
        data_source=eta.data_source,
        data_mode=eta.data_mode.value,
        quality_flag=eta.quality_flag.value,
        prediction_status=eta.prediction_status.value,
        eta_method=eta.eta_method.value,
        confidence_note=eta.confidence_note,
        reason=eta.reason,
    )


@router.get("/arrival", response_model=ArrivalPredictionResponse)
def get_arrival_predictions(
    vehicle_id: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    vehicles = svc.vehicle_service.store.list_latest(route_id=route_id, vehicle_id=vehicle_id)
    if not vehicles:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
        )

    etas = []
    for rec in vehicles:
        preds = svc.arrival_predictor.predict_upcoming_stops(
            rec, traffic_service=svc.traffic_service, max_stops=max_stops
        )
        for p in preds:
            if stop_id is None or p.stop_id == stop_id:
                etas.append(_to_eta_item(p))

    if not etas:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="No arrival predictions available for the requested filter.",
        )

    return ArrivalPredictionResponse(items=etas, data_mode=etas[0].data_mode)


@router.get("/arrival/routes/{route_id}", response_model=ArrivalPredictionResponse)
def get_route_arrival_predictions(
    route_id: str,
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    return get_arrival_predictions(
        vehicle_id=None,
        route_id=route_id,
        stop_id=None,
        max_stops=max_stops,
        svc=svc,
    )


def _to_eta_item(eta) -> StopETAResponseItem:
    return StopETAResponseItem(
        vehicle_id=eta.vehicle_id,
        route_id=eta.route_id,
        trip_id=eta.trip_id,
        stop_id=eta.stop_id,
        stop_name=eta.stop_name,
        predicted_arrival_utc=eta.predicted_arrival_utc.isoformat() if eta.predicted_arrival_utc else None,
        remaining_travel_time_sec=eta.remaining_travel_time_sec,
        prediction_timestamp_utc=eta.prediction_timestamp_utc.isoformat(),
        forecast_horizon_minutes=eta.forecast_horizon_minutes,
        data_source=eta.data_source,
        data_mode=eta.data_mode.value,
        quality_flag=eta.quality_flag.value,
        prediction_status=eta.prediction_status.value,
        eta_method=eta.eta_method.value,
        confidence_note=eta.confidence_note,
        reason=eta.reason,
    )


@router.get("/arrival", response_model=ArrivalPredictionResponse)
def get_arrival_predictions(
    vehicle_id: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    vehicles = svc.vehicle_service.store.list_latest(route_id=route_id, vehicle_id=vehicle_id)
    if not vehicles:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
        )

    etas = []
    for rec in vehicles:
        preds = svc.arrival_predictor.predict_upcoming_stops(
            rec, traffic_service=svc.traffic_service, max_stops=max_stops
        )
        for p in preds:
            if stop_id is None or p.stop_id == stop_id:
                etas.append(_to_eta_item(p))

    if not etas:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="No arrival predictions available for the requested filter.",
        )

    return ArrivalPredictionResponse(items=etas, data_mode=etas[0].data_mode)


@router.get("/arrival/routes/{route_id}", response_model=ArrivalPredictionResponse)
def get_route_arrival_predictions(
    route_id: str,
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    return get_arrival_predictions(route_id=route_id, max_stops=max_stops, svc=svc)



    try:
        svc.forecast_service.train_from_safe_filename(
            filename=req.dataset_filename,
            model_version=req.model_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return TrafficModelStatusResponse(**svc.forecast_service.get_model_status())


def _to_demand_resp(fc) -> DemandForecastResponse:
    return DemandForecastResponse(
        forecast_id=fc.forecast_id,
        route_id=fc.route_id,
        stop_id=fc.stop_id,
        target_field=fc.target_field,
        forecast_horizon_minutes=fc.forecast_horizon_minutes,
        predicted_value=fc.predicted_value,
        model_version=fc.model_version,
        dataset_fingerprint=fc.dataset_fingerprint,
        data_source=fc.data_source,
        data_mode=fc.data_mode.value,
        quality_flag=fc.quality_flag.value,
        prediction_timestamp_utc=fc.prediction_timestamp_utc.isoformat(),
        training_period_utc=fc.training_period_utc,
        confidence_note=fc.confidence_note,
    )


@router.get("/demand", response_model=DemandForecastResponse)
def get_demand_forecast(
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    fc = svc.demand_service.forecast(
        route_id=route_id,
        stop_id=stop_id,
        target=target,
        horizon_minutes=horizon_minutes,
    )
    return _to_demand_resp(fc)


@router.get("/demand/routes/{route_id}", response_model=DemandForecastResponse)
def get_route_demand_forecast(
    route_id: str,
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return _to_demand_resp(
        svc.demand_service.forecast(route_id=route_id, target=target, horizon_minutes=horizon_minutes)
    )


@router.get("/demand/stops/{stop_id}", response_model=DemandForecastResponse)
def get_stop_demand_forecast(
    stop_id: str,
    horizon_minutes: int = Query(15, ge=5, le=1440),
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return _to_demand_resp(
        svc.demand_service.forecast(stop_id=stop_id, target=target, horizon_minutes=horizon_minutes)
    )


@router.get("/demand/models/status", response_model=DemandModelStatusResponse)
def get_demand_models_status(
    target: DemandTarget = Query(DemandTarget.BOARDING_COUNT),
    svc: ApplicationService = Depends(get_app_service),
):
    return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target))


@router.post("/demand/models/train", response_model=DemandModelStatusResponse)
def train_demand_models(
    req: DemandModelTrainRequest,
    svc: ApplicationService = Depends(get_app_service),
):
    target_enum = DemandTarget(req.target)
    if req.dataset_filename is None:
        svc.demand_service.train_from_records(
            records=svc.demand_service.historical_records,
            dataset_fingerprint=svc.demand_service.dataset_fingerprint or "empty",
            target=target_enum,
            model_version=req.model_version,
        )
        return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target_enum))

    try:
        svc.demand_service.train_from_safe_filename(
            filename=req.dataset_filename,
            target=target_enum,
            model_version=req.model_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return DemandModelStatusResponse(**svc.demand_service.get_model_status(target=target_enum))


def _to_eta_item(eta) -> StopETAResponseItem:
    return StopETAResponseItem(
        vehicle_id=eta.vehicle_id,
        route_id=eta.route_id,
        trip_id=eta.trip_id,
        stop_id=eta.stop_id,
        stop_name=eta.stop_name,
        predicted_arrival_utc=eta.predicted_arrival_utc.isoformat() if eta.predicted_arrival_utc else None,
        remaining_travel_time_sec=eta.remaining_travel_time_sec,
        prediction_timestamp_utc=eta.prediction_timestamp_utc.isoformat(),
        forecast_horizon_minutes=eta.forecast_horizon_minutes,
        data_source=eta.data_source,
        data_mode=eta.data_mode.value,
        quality_flag=eta.quality_flag.value,
        prediction_status=eta.prediction_status.value,
        eta_method=eta.eta_method.value,
        confidence_note=eta.confidence_note,
        reason=eta.reason,
    )


@router.get("/arrival", response_model=ArrivalPredictionResponse)
def get_arrival_predictions(
    vehicle_id: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    vehicles = svc.vehicle_service.store.list_latest(route_id=route_id, vehicle_id=vehicle_id)
    if not vehicles:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
        )

    etas = []
    for rec in vehicles:
        preds = svc.arrival_predictor.predict_upcoming_stops(
            rec, traffic_service=svc.traffic_service, max_stops=max_stops
        )
        for p in preds:
            if stop_id is None or p.stop_id == stop_id:
                etas.append(_to_eta_item(p))

    if not etas:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="No arrival predictions available for the requested filter.",
        )

    return ArrivalPredictionResponse(items=etas, data_mode=etas[0].data_mode)


@router.get("/arrival/routes/{route_id}", response_model=ArrivalPredictionResponse)
def get_route_arrival_predictions(
    route_id: str,
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    return get_arrival_predictions(
        vehicle_id=None,
        route_id=route_id,
        stop_id=None,
        max_stops=max_stops,
        svc=svc,
    )


def _to_eta_item(eta) -> StopETAResponseItem:
    return StopETAResponseItem(
        vehicle_id=eta.vehicle_id,
        route_id=eta.route_id,
        trip_id=eta.trip_id,
        stop_id=eta.stop_id,
        stop_name=eta.stop_name,
        predicted_arrival_utc=eta.predicted_arrival_utc.isoformat() if eta.predicted_arrival_utc else None,
        remaining_travel_time_sec=eta.remaining_travel_time_sec,
        prediction_timestamp_utc=eta.prediction_timestamp_utc.isoformat(),
        forecast_horizon_minutes=eta.forecast_horizon_minutes,
        data_source=eta.data_source,
        data_mode=eta.data_mode.value,
        quality_flag=eta.quality_flag.value,
        prediction_status=eta.prediction_status.value,
        eta_method=eta.eta_method.value,
        confidence_note=eta.confidence_note,
        reason=eta.reason,
    )


@router.get("/arrival", response_model=ArrivalPredictionResponse)
def get_arrival_predictions(
    vehicle_id: Optional[str] = Query(None),
    route_id: Optional[str] = Query(None),
    stop_id: Optional[str] = Query(None),
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    vehicles = svc.vehicle_service.store.list_latest(route_id=route_id, vehicle_id=vehicle_id)
    if not vehicles:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
        )

    etas = []
    for rec in vehicles:
        preds = svc.arrival_predictor.predict_upcoming_stops(
            rec, traffic_service=svc.traffic_service, max_stops=max_stops
        )
        for p in preds:
            if stop_id is None or p.stop_id == stop_id:
                etas.append(_to_eta_item(p))

    if not etas:
        return ArrivalPredictionResponse(
            items=[],
            data_mode="UNAVAILABLE",
            message="No arrival predictions available for the requested filter.",
        )

    return ArrivalPredictionResponse(items=etas, data_mode=etas[0].data_mode)


@router.get("/arrival/routes/{route_id}", response_model=ArrivalPredictionResponse)
def get_route_arrival_predictions(
    route_id: str,
    max_stops: int = Query(5, ge=1, le=20),
    svc: ApplicationService = Depends(get_app_service),
):
    return get_arrival_predictions(route_id=route_id, max_stops=max_stops, svc=svc)



