from decimal import Decimal, ROUND_HALF_UP
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
import requests
from django.conf import settings
from .services import get_exchange_rate_usd_to
import logging
logger = logging.getLogger(__name__)

class CostsConvertedAPIView(APIView):
    def get(self, request):
        target_currency_list = request.query_params.getlist('currency')
        target_currency = (target_currency_list[0] if target_currency_list else 'PLN').upper()
        filters = {k: v for k, v in request.query_params.items() if k.lower() != 'currency'}

        try:
            resp = requests.get(
                settings.STAG_BASE_URL,
                params={**filters, 'secret_key': settings.STAG_SECRET_KEY},
                headers={'User-Agent': 'converter/1.0'},
                timeout=10
            )
            resp.raise_for_status()
            internal_data = resp.json()
        except requests.RequestException as e:
            logger.exception("Staging API request failed")
            return Response({"error": "Staging API request failed", "detail": str(e)}, status=status.HTTP_502_BAD_GATEWAY)

        data = []
        top_data = internal_data.get('data') if isinstance(internal_data, dict) else None
        if isinstance(top_data, list):
            for it in top_data:
                campaign = it.get('campaign') or it.get('campaign_name') or 'Unknown campaign'
                try:
                    cost_usd = Decimal(str(it.get('cost_usd', it.get('budget_spent_this_month', 0) or 0)))
                except Exception:
                    cost_usd = Decimal('0')
                data.append({
                    'campaign': campaign,
                    'cost_usd': float(cost_usd)
                })
        else:
            for color in ['red', 'yellow', 'green']:
                metrics = internal_data.get(color, {}).get('metrics', []) if isinstance(internal_data, dict) else []
                for m in metrics:
                    try:
                        cost_usd = Decimal(str(m.get('budget_spent_this_month', 0) or 0))
                    except Exception:
                        cost_usd = Decimal('0')
                    campaign_name = m.get('campaign_name') or m.get('campaign') or 'Unknown campaign'
                    data.append({
                        'campaign': campaign_name,
                        'cost_usd': float(cost_usd)
                    })

        if not data:
            try:
                rate = Decimal(str(get_exchange_rate_usd_to(target_currency)))
                exchange_rate_value = float(rate)
            except Exception as e:
                logger.exception("Failed to fetch exchange rate for empty data response")
                exchange_rate_value = None

            return Response({
                "currency": target_currency,
                "exchange_rate": exchange_rate_value,
                "data": [],
                "message": "No campaigns found in staging API response."
            }, status=status.HTTP_200_OK)

        try:
            rate = Decimal(str(get_exchange_rate_usd_to(target_currency)))
        except Exception as e:
            logger.exception("Failed to fetch exchange rate")
            return Response({"error": "Failed to get exchange rate", "detail": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        target_field = f"cost_{target_currency.lower()}"
        for item in data:
            try:
                cost_usd = Decimal(str(item.get('cost_usd', 0) or 0))
            except Exception:
                cost_usd = Decimal('0')
            converted = (cost_usd * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            item[target_field] = float(converted)

        return Response({
            "currency": target_currency,
            "exchange_rate": float(rate),
            "data": data
        })
    