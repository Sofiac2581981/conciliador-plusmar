"""python -m app.alertas  -> envía el resumen diario por mail (lo ejecuta el timer de las 08:00)."""
from .extras import main_alertas

if __name__ == "__main__":
    main_alertas()
