from django.db import models


class FuelPriceImport(models.Model):
    """One load of the price file. Its id versions every cached plan."""

    created_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=255)
    station_count = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.source} ({self.station_count} stations)"


class FuelStation(models.Model):
    class Precision(models.TextChoices):
        EXIT = "exit", "Interstate exit"
        CITY = "city", "City centre"

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    price = models.DecimalField(max_digits=10, decimal_places=8, help_text="USD per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()
    precision = models.CharField(max_length=4, choices=Precision.choices)

    def __str__(self):
        return f"{self.name}, {self.city}, {self.state}"


class Place(models.Model):
    """A US city or ZIP code, so that most lookups need no geocoding API."""

    key = models.CharField(max_length=100, help_text="Normalized city name, or a ZIP code")
    name = models.CharField(max_length=100)
    state = models.CharField(max_length=2)
    latitude = models.FloatField()
    longitude = models.FloatField()
    population = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "state"], name="unique_place_key_state")
        ]

    def __str__(self):
        return f"{self.name}, {self.state}"
