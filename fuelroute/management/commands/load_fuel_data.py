from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuelroute.models import FuelPriceImport, FuelStation, Place
from fuelroute.services.station_import import DATA_DIR, read_exits, read_places, read_stations

BATCH = 2000


class Command(BaseCommand):
    help = "Load US places and the fuel price file. Safe to run again with a new file."

    def add_arguments(self, parser):
        parser.add_argument(
            "csv_path",
            nargs="?",
            type=Path,
            default=DATA_DIR / "fuel-prices-for-be-assessment.csv",
        )

        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Do nothing when prices are already loaded, so that restarts keep the cache.",
        )

    def handle(self, csv_path, if_empty, **options):
        if if_empty and FuelPriceImport.objects.exists():
            self.stdout.write("Fuel prices are already loaded.")
            return
        if not csv_path.is_file():
            raise CommandError(f"File not found: {csv_path}")

        places = list(read_places())
        points = {(p.key, p.state): (p.latitude, p.longitude) for p in places}
        stations, report = read_stations(csv_path, points, read_exits())
        if not stations:
            raise CommandError("The file contains no usable US stations; nothing was changed.")

        # All or nothing, so that requests never see a half-loaded price list.
        with transaction.atomic():
            Place.objects.all().delete()
            Place.objects.bulk_create(places, batch_size=BATCH)
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=BATCH)
            FuelPriceImport.objects.create(source=csv_path.name, station_count=len(stations))

        self.stdout.write(f"Places loaded: {len(places)}")
        for name, value in report.items():
            self.stdout.write(f"{name}: {value}")
