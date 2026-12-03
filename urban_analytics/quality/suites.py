from datetime import datetime, timedelta

import great_expectations.expectations as gxe

from urban_analytics.quality.datasets import month_window

TAXI_COLUMNS = [
    "VendorID", "tpep_pickup_datetime", "tpep_dropoff_datetime", "passenger_count", "trip_distance",
    "RatecodeID", "PULocationID", "DOLocationID", "payment_type", "fare_amount", "tip_amount", "total_amount",
]
BOROUGHS = ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island", "EWR", "Unknown", "N/A"]
WEATHER_COLUMNS = ["weather_date", "temperature_max_c", "temperature_min_c", "temperature_mean_c", "precipitation_mm"]


def taxi_trips(month: str) -> list:
    window = month_window(month)
    month_start = datetime.combine(window.start, datetime.min.time())
    month_end = month_start + timedelta(days=(window.end - window.start).days + 1)
    return [
        gxe.ExpectTableRowCountToBeBetween(min_value=1_000_000, max_value=6_000_000,
                                           description="Monthly volume looks like a full month"),
        gxe.ExpectTableColumnsToMatchSet(column_set=TAXI_COLUMNS, exact_match=False,
                                         description="Required TLC columns are present"),
        *[
            gxe.ExpectColumnValuesToNotBeNull(column=column, description=f"{column} is never empty")
            for column in ("tpep_pickup_datetime", "tpep_dropoff_datetime", "PULocationID", "DOLocationID", "fare_amount")
        ],
        gxe.ExpectColumnValuesToNotBeNull(column="passenger_count", mostly=0.97,
                                          description="passenger_count filled in at least 97 % of trips"),
        gxe.ExpectColumnValuesToBeBetween(column="tpep_pickup_datetime", min_value=month_start, max_value=month_end,
                                          description=f"Pickups belong to {month}"),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="tpep_dropoff_datetime", column_B="tpep_pickup_datetime",
                                                    mostly=0.999, description="Dropoff after pickup"),
        gxe.ExpectColumnValuesToBeBetween(column="PULocationID", min_value=1, max_value=265,
                                          description="Pickup zone is a known zone (1-265)"),
        gxe.ExpectColumnValuesToBeBetween(column="DOLocationID", min_value=1, max_value=265, mostly=0.99,
                                          description="Dropoff zone is a known zone (1-265)"),
        gxe.ExpectColumnValuesToBeInSet(column="VendorID", value_set=[1, 2, 6, 7],
                                        description="VendorID is a TLC provider code"),
        gxe.ExpectColumnValuesToBeInSet(column="payment_type", value_set=[0, 1, 2, 3, 4, 5, 6],
                                        description="payment_type uses the TLC dictionary"),
        gxe.ExpectColumnValuesToBeInSet(column="RatecodeID", value_set=[1, 2, 3, 4, 5, 6, 99], mostly=0.99,
                                        description="RatecodeID uses the TLC dictionary"),
        gxe.ExpectColumnValuesToBeBetween(column="fare_amount", min_value=0, max_value=1000,
                                          description="Fare is between 0 and 1000 USD"),
        gxe.ExpectColumnValuesToBeBetween(column="trip_distance", min_value=0, max_value=200, mostly=0.999,
                                          description="Trip distance is between 0 and 200 miles"),
        gxe.ExpectColumnValuesToBeBetween(column="passenger_count", min_value=1, max_value=6, mostly=0.98,
                                          description="1-6 passengers when filled in"),
        gxe.ExpectColumnMeanToBeBetween(column="fare_amount", min_value=12, max_value=25,
                                        description="Average fare 12-25 USD"),
        gxe.ExpectColumnMedianToBeBetween(column="trip_distance", min_value=1, max_value=3,
                                          description="Median trip 1-3 miles"),
        gxe.ExpectColumnStdevToBeBetween(column="fare_amount", min_value=5, max_value=30,
                                         description="Fare spread is stable"),
        gxe.ExpectColumnQuantileValuesToBeBetween(
            column="fare_amount",
            quantile_ranges={"quantiles": [0.05, 0.5, 0.95],
                             "value_ranges": [[3, 8], [9, 16], [45, 75]]},
            description="Fare distribution (5th, 50th, 95th percentile)",
        ),
        gxe.ExpectColumnMeanToBeBetween(column="tip_amount", min_value=2, max_value=5,
                                        description="Average tip 2-5 USD"),
        gxe.ExpectColumnMostCommonValueToBeInSet(column="passenger_count", value_set=[1],
                                                 description="Most trips have one passenger"),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="total_amount", column_B="fare_amount", or_equal=True,
                                                    mostly=0.99, description="Total amount covers the fare"),
    ]


def taxi_zones(month: str) -> list:
    return [
        gxe.ExpectTableRowCountToEqual(value=265, description="265 zones in the lookup"),
        gxe.ExpectColumnValuesToBeUnique(column="LocationID", description="LocationID is unique"),
        gxe.ExpectColumnValuesToNotBeNull(column="Zone", description="Every zone has a name"),
        gxe.ExpectColumnValuesToBeInSet(column="Borough", value_set=BOROUGHS, description="Borough is a NYC borough"),
        gxe.ExpectColumnDistinctValuesToContainSet(column="Borough", value_set=BOROUGHS[:5],
                                                   description="All five boroughs are present"),
    ]


def weather(month: str) -> list:
    window = month_window(month)
    days = (window.end - window.start).days + 1
    return [
        gxe.ExpectTableRowCountToEqual(value=days, description=f"One row per day ({days})"),
        gxe.ExpectTableColumnsToMatchSet(column_set=WEATHER_COLUMNS, exact_match=False,
                                         description="Required weather columns are present"),
        gxe.ExpectColumnValuesToBeUnique(column="weather_date", description="One row per date"),
        *[
            gxe.ExpectColumnValuesToNotBeNull(column=column, description=f"{column} is never empty")
            for column in WEATHER_COLUMNS
        ],
        gxe.ExpectColumnValuesToBeBetween(column="temperature_mean_c", min_value=-30, max_value=45,
                                          description="Mean temperature is physically plausible for NYC"),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="temperature_max_c", column_B="temperature_mean_c",
                                                    or_equal=True, description="Daily max >= daily mean"),
        gxe.ExpectColumnPairValuesAToBeGreaterThanB(column_A="temperature_mean_c", column_B="temperature_min_c",
                                                    or_equal=True, description="Daily mean >= daily min"),
        gxe.ExpectColumnValuesToBeBetween(column="precipitation_mm", min_value=0, max_value=250,
                                          description="Precipitation is between 0 and 250 mm"),
        gxe.ExpectColumnValuesToBeBetween(column="wind_speed_max_kmh", min_value=0, max_value=150,
                                          description="Max wind speed is plausible"),
    ]


SUITES = {"taxi_trips": taxi_trips, "taxi_zones": taxi_zones, "weather": weather}
