from django.db import models
from django.contrib.auth.models import AbstractUser
from django.conf import settings
import datetime
from decimal import Decimal
from .constants import TipoAFP, TipoSalud, TipoContrato, AreaEmpresa, ISAPRE_CHOICES
from .constants import AFP_TASAS_TOTALES, TASA_SALUD_LEGAL

import enum
from enum import Enum

class Usuarios(enum.Enum):
    ADMIN = 'admin'
    RRHH = 'rrhh'
    TRABAJADOR = 'trabajador'

class CustomUser(AbstractUser):
    rut = models.CharField(max_length=12, unique=True, verbose_name='RUT', null=True, blank=True)
    cargo = models.CharField(max_length=30, blank=True, null=True)
    fono = models.CharField(max_length=15, blank=True, null=True)
    departamento = models.CharField(max_length=30, blank=True, null=True)
    ESTADO_CHOICES = [
        ('rrhh', 'rrhh'),
        ('ventas', 'ventas'),
        
    ]
    departamento = models.CharField(max_length=10, choices=ESTADO_CHOICES, default='ventas')

    # Campos de Liquidación
    sueldo_base = models.DecimalField(max_digits=10, decimal_places=0, default=0) 
    afp = models.CharField(max_length=50, blank=True, null=True)
    fecha_ingreso_rrhh = models.DateField(
        null=True, 
        blank=True, 
        verbose_name="Fecha de Ingreso (RRHH)"
    )

    # Área del trabajador
    area= models.CharField(
        max_length=30, 
        choices=AreaEmpresa.choices,  
        default=AreaEmpresa.OPERACIONES, 
        verbose_name='Área de la Empresa',
        help_text='Departamento o unidad funcional al que pertenece el trabajador.'
    )

    
    # Previsión

    #  Usando TextChoices  opciones de AFP
    afp = models.CharField(
        max_length=20, 
        choices=TipoAFP.choices, 
        default=TipoAFP.NINGUNO, 
        verbose_name='AFP Afiliada'
    )
    
    tasa_afp_individual = models.DecimalField(
        max_digits=5, 
        decimal_places=4, 
        default=Decimal('0.11'), 
        verbose_name='Tasa Total AFP (10% + Comisión)'
    )
    # Salud    
    tipo_salud = models.CharField(
        max_length=10, 
        choices=TipoSalud.choices, 
        default=TipoSalud.FONASA, 
        verbose_name='Previsión de Salud'
    )
    isapre = models.CharField(
        max_length=20,
        choices=ISAPRE_CHOICES, 
        default='NINGUNA',      
        verbose_name='Isapre Afiliada'
    )
    
    plan_salud_monto = models.DecimalField(
        max_digits=10, 
        decimal_places=0, 
        default=0, 
        verbose_name='Costo Fijo Plan Salud (Si es Isapre > 7%)'
    ) 
    # Contrato
    tipo_contrato = models.CharField(
        max_length=5,
        choices=TipoContrato.choices,
        default=TipoContrato.INDEFINIDO,
        verbose_name='Tipo de Contrato'
    )
    tasa_comision_venta = models.DecimalField(
    max_digits=5,
    decimal_places=4,
    default=Decimal('0.05'),  # Por ejemplo, 5% de comisión
    verbose_name='Tasa de Comisión sobre Ventas (Ej: 0.05 para 5%)',
    null=True, 
    blank=True 
    )

    esta_afiliado_seguro_cesantia = models.BooleanField(default=True, verbose_name='Afiliado a Seguro de Cesantía')

    firma_digital = models.ImageField(
            upload_to='firmas/', 
            null=True, 
            blank=True, 
            verbose_name='Firma Digital del Empleado'
        )    
    

    # ----------------------------------------------------
    # CAMPOS MFA
    # ----------------------------------------------------
    mfa_secret = models.CharField(max_length=32, blank=True, null=True)
    mfa_enable = models.BooleanField(default=False)
    
    def __str__(self):
        return self.email

class Asistencia(models.Model):
    trabajador = models.ForeignKey('CustomUser', on_delete=models.CASCADE)
    fecha = models.DateField(default=datetime.date.today, editable=False)
    hora_entrada = models.DateTimeField(null=True, blank=True)
    hora_salida = models.DateTimeField(null=True, blank=True)
    justificacion = models.TextField(blank=True, null=True)


class Vacaciones(models.Model):
    # Relaciona la solicitud con el usuario que la realiza
    usuario = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    
    # Datos de la solicitud
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    dias_solicitados = models.IntegerField(default=0)
    comentario = models.TextField(blank=True, null=True)
    documento_adjunto = models.FileField(upload_to='vacaciones_adjuntos/', blank=True, null=True)
    
    # Estado de la solicitud
    ESTADO_CHOICES = [
        ('PENDIENTE', 'Pendiente'),
        ('APROBADA', 'Aprobada'),
        ('RECHAZADA', 'Rechazada'),
    ]
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default='PENDIENTE')
    
    fecha_solicitud = models.DateTimeField(auto_now_add=True)


    #--------------Nuevo agregado--------------------------------------------
    #------------------------------------------------------------------------
    fecha_aprobacion = models.DateField(null=True, blank=True, verbose_name="Fecha de Aprobación/Rechazo")
    razon_rechazo = models.TextField(blank=True, null=True, verbose_name="Razón de Rechazo (si aplica)")

    def __str__(self):
        return f"Solicitud de {self.usuario.username} ({self.fecha_inicio} a {self.fecha_fin})"

    
# --- Modelos para Liquidación de Sueldo ---


class Venta(models.Model):
    """
    Registra una venta realizada por un trabajador para calcular comisiones.
    """
    trabajador = models.ForeignKey(CustomUser, on_delete=models.CASCADE, verbose_name='Vendedor')
    fecha_venta = models.DateField(default=datetime.date.today, verbose_name='Fecha de Venta')
    monto_total = models.DecimalField(max_digits=10, decimal_places=0, verbose_name='Monto Total de la Venta (CLP)')
    
    # Podrías añadir un campo para saber si la comisión ya fue liquidada
    liquidada = models.BooleanField(default=False, verbose_name='Liquidada en Nómina')

    liquidacion = models.ForeignKey(
        'Liquidacion', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        verbose_name='Liquidación Asociada'
    )

    class Meta:
        verbose_name = 'Venta'
        verbose_name_plural = 'Ventas'
        ordering = ['-fecha_venta']

    def __str__(self):
        return f'Venta de ${self.monto_total} por {self.trabajador.username} ({self.fecha_venta})'


class Liquidacion(models.Model):
    """Representa una liquidación de sueldo mensual generada para un trabajador."""
    trabajador = models.ForeignKey(CustomUser, on_delete=models.CASCADE, verbose_name='Trabajador')
    periodo_mes = models.PositiveSmallIntegerField(verbose_name='Mes del Periodo')
    periodo_ano = models.PositiveSmallIntegerField(verbose_name='Año del Periodo')
    fecha_emision = models.DateField(default=datetime.date.today, verbose_name='Fecha de Emisión')
    
    sueldo_base = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Sueldo Base Calculado')
    desc_salud = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Descuento Salud')         
    desc_prevision = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Descuento Previsión')

    
    ESTADO_CHOICES = [
        ('PENDIENTE_FIRMA', 'Pendiente de Firma'),
        ('FIRMADA', 'Firmada por Trabajador'),
        ('ADUCIDA', 'Aducida / Disputada'),
    ]
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='PENDIENTE_FIRMA', verbose_name='Estado de Firma')

    # Totales de la Liquidación
    total_haberes = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Total Haberes (Sueldo Bruto)')
    total_descuentos = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Total Descuentos')
    sueldo_liquido = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='Sueldo Líquido')

    # CAMPOS REQUERIDOS PARA LA FIRMA ELECTRÓNICA
    fecha_firma = models.DateTimeField(null=True, blank=True, verbose_name='Fecha y Hora de Firma')
    hash_documento = models.CharField(max_length=64, null=True, blank=True, verbose_name='Hash SHA-256 del Documento Firmado')

    class Meta:
        # Asegura que solo haya una liquidación por trabajador y periodo
        unique_together = ('trabajador', 'periodo_mes', 'periodo_ano') 
        verbose_name = 'Liquidación'
        verbose_name_plural = 'Liquidaciones'
        ordering = ['-periodo_ano', '-periodo_mes']

    def __str__(self):
        return f'Liquidación de {self.trabajador.username} - {self.periodo_mes}/{self.periodo_ano}'

class DetalleHaber(models.Model):
    """Detalle de un haber (ingreso/bono) en una liquidación."""
    TIPO_HABER_CHOICES = [
        ('BASE', 'Sueldo Base'),
        ('COMISION', 'Comisión'),
        ('BONO', 'Bono/Gratificación'),
        ('EXTRAS', 'Horas Extraordinarias'),
    ]
    liquidacion = models.ForeignKey(Liquidacion, related_name='haberes_detalle', on_delete=models.CASCADE)
    tipo = models.CharField(max_length=30, choices=TIPO_HABER_CHOICES, default='BASE')
    descripcion = models.CharField(max_length=100)
    monto = models.DecimalField(max_digits=10, decimal_places=0)

    def __str__(self):
        return f'{self.descripcion}: ${self.monto}'

class DetalleDescuento(models.Model):
    """Detalle de un descuento (legal o pactado) en una liquidación."""
    TIPO_DESCUENTO_CHOICES = [
        ('LEGAL', 'Descuento Legal (AFP, Salud, IU)'),
        ('ANTICIPO', 'Anticipo'),
        ('ADICIONAL', 'Descuento Adicional'),
    ]
    liquidacion = models.ForeignKey(Liquidacion, related_name='descuentos_detalle', on_delete=models.CASCADE)
    tipo = models.CharField(max_length=30, choices=TIPO_DESCUENTO_CHOICES, default='LEGAL')
    descripcion = models.CharField(max_length=100)
    monto = models.DecimalField(max_digits=10, decimal_places=0)

    def __str__(self):
        return f'{self.descripcion}: ${self.monto}'

#SUGERENCIAS
class Sugerencia(models.Model):
    usuario = models.ForeignKey(CustomUser, on_delete=models.CASCADE, null=True, blank=True)
    nombre = models.CharField(max_length=150)
    correo = models.EmailField()
    sugerencia = models.TextField()
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    leida = models.BooleanField(default=False)

def __str__(self):
    return f"Sugerencia de {self.nombre} - {self.fecha_creacion.strftime('%d/%m/%Y')}"



