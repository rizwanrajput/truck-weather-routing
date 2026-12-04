from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .providers import ProviderError, openmeteo, tomtom
from .serializers import PlanRequestSerializer
from .services import plan_trip


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def places(request):
    """Type-ahead search for the origin and destination boxes."""
    query = request.query_params.get("q", "").strip()
    if len(query) < 3:
        return Response([])
    try:
        return Response(tomtom.search_places(query))
    except ProviderError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)


@api_view(["POST"])
def plan(request):
    """Three routes with checkpoints, risk, a recommendation and heatmap data.

    If the weather service is rate limiting this server, the reply is instead
    {"weather_requests": [...]}: the client fetches those URLs and posts the
    same trip again with the results under "weather".
    """
    serializer = PlanRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        result = plan_trip(
            origin=dict(data["origin"]),
            destination=dict(data["destination"]),
            departure=data["departure"],
            load_lb=data["load_weight_lb"],
            interval_miles=data["interval_miles"],
            supplied_weather=data.get("weather"),
        )
    except openmeteo.WeatherNeeded as needed:
        return Response({"weather_requests": needed.requests})
    except ProviderError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
    return Response(result)
