from django.db import models
from decimal import Decimal

# --- CLASES TextChoices (para CHOICES en el modelo) ---

class TipoAFP(models.TextChoices):
    HABITAT = 'HABITAT', 'AFP Habitat'
    CAPITAL = 'CAPITAL', 'AFP Capital'
    MODELO = 'MODELO', 'AFP Modelo'
    CUPRUM = 'CUPRUM', 'AFP Cuprum'
    PLANVITAL = 'PLANVITAL', 'AFP PlanVital'
    PROVIDA = 'PROVIDA', 'AFP ProVida'
    NINGUNO = 'NINGUNO', 'No Afiliado'

class TipoSalud(models.TextChoices):
    FONASA = 'FONASA', 'Fondo Nacional de Salud'
    ISAPRE = 'ISAPRE', 'Institución de Salud Previsional'
    NINGUNO = 'NINGUNO', 'No Aplica'

class TipoContrato(models.TextChoices):
    INDEFINIDO = 'INDEF', 'Indefinido'
    PLAZO_FIJO = 'PLAZO', 'Plazo Fijo'
    FAENA = 'FAENA', 'Por Obra o Faena'
    HONORARIOS = 'HONOR', 'Honorarios'


class AreaEmpresa(models.TextChoices):
    RRHH = 'RRHH', 'Recursos Humanos'
    VENTAS = 'VENTAS', 'Comercial y Ventas'
    FINANZAS = 'FINANZAS', 'Finanzas y Contabilidad'
    OPERACIONES = 'OPERACIONES', 'Operaciones y Logística'
    TI = 'TI', 'Tecnología de la Información'
    GERENCIA = 'GERENCIA', 'Gerencia General'

# --- TASAS LEGALES Y CONFIGURACIÓN GENERAL ---
TASA_SALUD_LEGAL = Decimal('0.07')     
TASA_CESANTIA_TRABAJADOR = Decimal('0.006')

# --- CONFIGURACIÓN DE ISAPRES 
ISAPRE_CONFIGURACION = {
    'NINGUNA': 'No Aplica (FONASA)',
    'COLMENA': 'Isapre Colmena',
    'CRUZBLANCA': 'Isapre Cruz Blanca',
    'CONSALUD': 'Isapre Consalud',
}

# Generamos las opciones para el campo choices en el modelo
ISAPRE_CHOICES = [(clave, nombre) for clave, nombre in ISAPRE_CONFIGURACION.items()]


# --- TASAS TOTALES DE AFP (10% OBLIGATORIO + COMISIÓN) ---
AFP_TASAS_TOTALES = {
    'HABITAT': Decimal('0.1127'),
    'CAPITAL': Decimal('0.1144'),
    'MODELO': Decimal('0.1077'),
    'CUPRUM': Decimal('0.1144'),
    'PLANVITAL': Decimal('0.1116'),
    'PROVIDA': Decimal('0.1145'),
    'NINGUNO': Decimal('0.00'), 
}

# --- IMPUESTO ÚNICO DE SEGUNDA CATEGORÍA (IUSC) ---
UTM_VIGENTE = Decimal('65000') 

TRAMOS_IUSC = [
    # (Desde, Tasa, Monto a Rebajar) - Monto a Rebajar ya calculado en CLP
    (Decimal('0'), Decimal('0.00'), Decimal('0')), 
    (Decimal('13.5') * UTM_VIGENTE, Decimal('0.04'), Decimal('0.54') * UTM_VIGENTE), 
    (Decimal('30') * UTM_VIGENTE, Decimal('0.08'), Decimal('1.74') * UTM_VIGENTE), 
    # Agrega más tramos según la tabla oficial (es importante tener la tabla completa)
]