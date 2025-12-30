from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate, get_user_model
from .forms import UserRegisterForm, FirmaForm
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from .models import Asistencia, CustomUser, Vacaciones, Liquidacion, DetalleHaber, DetalleDescuento, Venta, Sugerencia
from django.db import transaction, models
from calendar import monthrange
from decimal import Decimal
from .constants import (AreaEmpresa, TipoAFP, TipoSalud, TipoContrato, AFP_TASAS_TOTALES,
 TASA_SALUD_LEGAL, TASA_CESANTIA_TRABAJADOR, UTM_VIGENTE, TRAMOS_IUSC, ISAPRE_CHOICES, ISAPRE_CONFIGURACION)
from .models import TipoSalud


#pdf
from django.http import HttpResponse
from django.template.loader import render_to_string
from xhtml2pdf import pisa
from io import BytesIO
from django.conf import settings
import os

from django.db.models import Sum
from django.utils import timezone
import datetime
from datetime import date, timedelta 
import pyotp
import qrcode
import io
import base64
from django.core.files.base import ContentFile

#reportes
import csv
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
from reportlab.lib.styles import getSampleStyleSheet
from django.contrib.auth.decorators import login_required

from django.db.models import Count, Q
from django.http import HttpResponse 
from openpyxl import Workbook
from dateutil.relativedelta import relativedelta
import matplotlib.pyplot as plt
from collections import Counter


from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm


#----------------------------------------------------

def home(request):
    """Vista de inicio principal que muestra los días de vacaciones disponibles."""
    user = request.user 
    dias_disponibles = 0
    
    if user.is_authenticated:
        try:
            saldo_total, dias_disponibles = obtener_saldo_vacaciones(user)
        except Exception as e:
            dias_disponibles = 0
            
    data = {'dias_disponibles': dias_disponibles} 
    return render(request, 'index.html', data)

def admin_rrhh(request):
    return redirect('admin:index')

#Primer paso para el Login
def login_page(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            if user.mfa_enable:
                messages.success(request, 'Ingrese su codigo.')
                return render(request, 'otp_verify.html', {'user_id': user.id})     
            login(request, user)
            # ADMIN PASA DIRECTAMENTE
            if user.is_superuser:
                return redirect('admin:index')
            return redirect('profile')
            
            messages.success(request, 'Ingrese su codigo.')
            return redirect('profile')
        else:
            messages.error(request, 'Usuario o contraseña incorrectos.')
    return render(request, 'login.html')

def _get_qr_code_data_uri(user):
    """Genera y devuelve el Data URI para el código QR de MFA de un usuario."""
    if not user.mfa_secret:
        user.mfa_secret = pyotp.random_base32()
        user.save()

    otp_uri = pyotp.totp.TOTP(user.mfa_secret).provisioning_uri(
        name=user.email,
        issuer_name="TiCaShop")
    
    qr = qrcode.make(otp_uri)
    buffer = io.BytesIO()
    qr.save(buffer, format="PNG")
    buffer.seek(0)
    qr_code_base64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{qr_code_base64}"

#Segundo paso del Login
def verify_mfa(request):
    if request.method == 'POST':
        otp = request.POST.get('otp_code')
        user_id = request.POST.get('user_id')
        if not user_id:
            messages.error(request, 'Usuario no registrado.')
            return render(request, 'otp_verify.html', {'user_id': user_id})
        
        user = CustomUser.objects.get(id=user_id)
        if verify_2fa_otp(user, otp):
            if request.user.is_authenticated:
                user.mfa_enable = True
                user.save()
                
                user.mfa_enable = False
                user.save()
                return  redirect('home')
            
            elif request.user.is_superuser:
                return redirect('admin:index')
            

            login(request, user)
            
            

        else:
            if request.user.is_authenticated:
                messages.error(request, 'Código OTP inválido. Inténtalo de nuevo.')
                context = {'qrcode': _get_qr_code_data_uri(user)}
                return render(request, 'profile.html', context)
            else:
                messages.error(request, 'Código OTP inválido. Inténtalo de nuevo.')
                return render(request, 'otp_verify.html', {'user_id': user_id})

    return render(request, 'otp_verify.html', {'user_id': request.user.id})

@login_required
def user_logout(request):
    logout(request)
    return redirect('home')

@login_required
def profile_view(request):
    user = request.user
    context = {}
    if not user.mfa_enable:
        context['qrcode'] = _get_qr_code_data_uri(user)
    return render(request, 'profile.html', context)



@login_required
def disable_mfa(request):
    user = request.user
    if user.mfa_enable:
        user.mfa_enable = False
        user.save()
        messages.success(request, 'MFA deshabilitado correctamente.')
        return redirect('profile')
    else:
        messages.info(request, 'MFA ya está deshabilitado.')
    return redirect('profile')
            
def verify_2fa_otp(user, otp):
    totp = pyotp.TOTP(user.mfa_secret)
    if totp.verify(otp):
        return True
    return False

       

#Trabajador
def vacaciones(request):
    vac_pendientes = Vacaciones.objects.filter(estado='PENDIENTE').count()
    
    data = {
        'vac_pendientes': vac_pendientes
        }
    
    return render(request, 'temTrabajador/vacaciones.html', data)



# === MÓDULO DE LIQUIDACIONES Y CÁLCULO DE COMISIONES ===


def calcular_simulacion_liquidacion(trabajador, periodo_mes, periodo_ano):
    """
    Simulación de cálculos para una liquidación, incluyendo comisiones del periodo.
    """
    # Inicializaciones
    ventas_del_periodo = Venta.objects.none() 
    monto_comision = Decimal('0')
    detalles_haberes = [] 
    
    # Periodo de cálculo
    dias_en_el_mes = monthrange(periodo_ano, periodo_mes)[1]
    fecha_inicio_periodo = datetime.date(periodo_ano, periodo_mes, 1)
    fecha_fin_periodo = datetime.date(periodo_ano, periodo_mes, dias_en_el_mes)
    
    # Comision solo area ventas
    if trabajador.area == AreaEmpresa.VENTAS: 
        ventas_del_periodo = Venta.objects.filter(
            trabajador=trabajador,
            fecha_venta__gte=fecha_inicio_periodo,
            fecha_venta__lte=fecha_fin_periodo,
        )
        
        total_ventas_raw = ventas_del_periodo.aggregate(total=models.Sum('monto_total'))['total'] 
        total_ventas = total_ventas_raw or Decimal('0')
        
        # Usamos la tasa de comisión específica del trabajador
        tasa_comision = trabajador.tasa_comision_venta or Decimal('0.00')
        
        # Calculamos el monto y lo redondeamos para uso posterior
        monto_comision_calc = total_ventas * tasa_comision
        monto_comision = monto_comision_calc.quantize(Decimal('1')) 
        
        if monto_comision > 0:
            detalles_haberes.append({
                'tipo': 'IMPN', 
                'descripcion': f'Comisión ({tasa_comision*100:.2f}%)', 
                'monto': monto_comision
            })
        
    # CALCULOS SUELDO
    sueldo_base_raw = trabajador.sueldo_base or Decimal('0')
    sueldo_base = Decimal(str(sueldo_base_raw)).quantize(Decimal('1'))
    
    # Total Imponible Base: Sueldo Base + Comisión (0 si no es vendedor)
    total_imponible_base = sueldo_base + monto_comision 
    total_imponible = total_imponible_base 

    # GRATIFICACIÓN LEGAL (25% CON TOPE)
    TASA_GRATIFICACION = Decimal('0.25')
    # IMM_VIGENTE debe estar definido en constants.py o importado
    # Revisa si debes usar IMM_VIGENTE o UTM_VIGENTE para el tope
    IMM_VIGENTE = Decimal('500000')
    TOPE_GRATIFICACION_MENSUAL = (Decimal('4.75') * IMM_VIGENTE) / 12

    # Calcular el 25% de la base (Sueldo Base + Comisión)
    gratificacion_25_porciento = total_imponible_base * TASA_GRATIFICACION

    # Aplicar el tope
    gratificacion_final = min(gratificacion_25_porciento, TOPE_GRATIFICACION_MENSUAL).quantize(Decimal('1'))

    # Sumar la gratificación al total imponible final
    total_imponible += gratificacion_final 

    gratificacion_int = int(gratificacion_final)
    total_haberes = total_imponible 
    
    # Descuentos Previsionales (AFP)

    codigo_afp = trabajador.afp 
    tasa_afp = AFP_TASAS_TOTALES.get(codigo_afp, Decimal('0.11')) 
    descuento_afp = (total_imponible * tasa_afp).quantize(Decimal('1'))
    descuento_afp_int = int(descuento_afp)

    # Descuentos de Salud
 
    descuento_salud_minimo = (total_imponible * TASA_SALUD_LEGAL).quantize(Decimal('1'))
    monto_final_salud = Decimal('0')
    descripcion_salud = ''

    if trabajador.tipo_salud == TipoSalud.FONASA:
        monto_final_salud = descuento_salud_minimo
        descripcion_salud = 'Cotización Salud (7% FONASA)'
        
    elif trabajador.tipo_salud == TipoSalud.ISAPRE:
        costo_plan_fijo = trabajador.plan_salud_monto or Decimal('0')
        monto_final_salud = max(costo_plan_fijo, descuento_salud_minimo).quantize(Decimal('1'))
        
        if monto_final_salud == costo_plan_fijo:
            descripcion_salud = 'Descuento Plan Isapre'
        else:
            descripcion_salud = 'Cotización Salud (7% Mínimo Legal)'

    descuento_salud_int = int(monto_final_salud)

  
    #  Otros Descuentos Legales (Cesantía e IUSC)

    
    # Seguro de Cesantía
    descuento_cesantia_int = 0
    if trabajador.tipo_contrato == TipoContrato.INDEFINIDO and trabajador.esta_afiliado_seguro_cesantia:
        descuento_cesantia = (total_imponible * TASA_CESANTIA_TRABAJADOR).quantize(Decimal('1'))
        descuento_cesantia_int = int(descuento_cesantia)

    # Cálculo IUSC
    sueldo_tributable = total_imponible - descuento_afp - monto_final_salud
    descuento_iusc_int = calcular_impuesto_unico(sueldo_tributable) # Asume que esta función existe y retorna un entero

    # Descuento Total
    total_descuentos = descuento_afp + monto_final_salud + Decimal(descuento_cesantia_int) + Decimal(descuento_iusc_int) 

    # Sueldo Líquido
    sueldo_liquido = total_haberes - total_descuentos

    # Detalles de Retorno

    haberes_list = [
        {'tipo': 'BASE', 'descripcion': 'Sueldo Base', 'monto': int(sueldo_base)},
        {'tipo': 'GRATIFICACION', 'descripcion': 'Gratificación Legal (25%)', 'monto': gratificacion_int},
    ]

    # Añadir la comisión si aplica
    if monto_comision > 0:
        haberes_list.append(
            {'tipo': 'COMISION', 'descripcion': f'Comisión s/ {total_ventas.quantize(Decimal("1"))}', 'monto': int(monto_comision)}
        )
    
    descuentos_list = [
        # AFP
        {'tipo': 'LEGAL', 'descripcion': f'Cotización AFP ({tasa_afp*100:.2f}%)', 'monto': descuento_afp_int}, 
        # SALUD
        {'tipo': 'LEGAL', 'descripcion': descripcion_salud, 'monto': descuento_salud_int},
    ]

    # Añadir Cesantía
    if descuento_cesantia_int > 0:
        descuentos_list.append({
            'tipo': 'LEGAL', 
            'descripcion': 'Seguro de Cesantía (0.6%)', 
            'monto': descuento_cesantia_int, 
        }) 
        
    # Añadir IUSC
    if descuento_iusc_int > 0:
        descuentos_list.append({
            'tipo': 'LEGAL',
            'descripcion': 'Impuesto Único Segunda Categoría',
            'monto': descuento_iusc_int,
        }) 
        
    # El resultado final usa los montos enteros redondeados
    resultado = {
        'total_haberes': int(total_haberes.quantize(Decimal('1'))),
        'total_descuentos': int(total_descuentos.quantize(Decimal('1'))),
        'sueldo_liquido': int(sueldo_liquido.quantize(Decimal('1'))),
        'haberes': haberes_list,
        'descuentos': descuentos_list,
        'ventas_periodo': ventas_del_periodo 
    }
    return resultado    

def calcular_impuesto_unico(renta_tributable):
    """Calcula el IUSC basado en la renta tributable."""
    renta = Decimal(renta_tributable)
    
    # Recorrer la tabla de tramos desde el más alto (si la tabla estuviera en orden inverso) 
    # o desde el más bajo (como está aquí)
    for limite, factor, rebaja in reversed(TRAMOS_IUSC):
        if renta > limite:
            impuesto = (renta * factor) - rebaja
            return int(impuesto.quantize(Decimal('1'))) # Redondeo al peso
            
    return 0 # Exento (si está en el primer tramo)

@login_required
def generacion_liquidacion_rrhh(request):

    if getattr(request.user, 'departamento', '').lower() != 'rrhh':
        messages.error(request, 'No tienes permiso para acceder a la generación de liquidaciones.')
        return redirect('home')

    trabajadores = CustomUser.objects.all().order_by('username')
    
    if request.method == 'POST':
        trabajador_id = request.POST.get('trabajador_id')
        mes = int(request.POST.get('mes'))
        ano = int(request.POST.get('ano'))
        
        trabajador = get_object_or_404(CustomUser, id=trabajador_id)
        
        # Verificar si ya existe liquidación para el periodo
        if Liquidacion.objects.filter(trabajador=trabajador, periodo_mes=mes, periodo_ano=ano).exists():
            messages.warning(request, f'Ya existe una liquidación para {trabajador.username} en {mes}/{ano}.')
            return redirect('generacion_liquidacion_rrhh')
            
        # Calcular la liquidación simulada (AHORA SE PASA MES Y AÑO)
        calculo = calcular_simulacion_liquidacion(trabajador, mes, ano)
        
        try:
            with transaction.atomic():
                #  Crear el registro principal de Liquidacion
                liquidacion = Liquidacion.objects.create(
                    trabajador=trabajador,
                    periodo_mes=mes,
                    periodo_ano=ano,
                    total_haberes=calculo['total_haberes'],
                    total_descuentos=calculo['total_descuentos'],
                    sueldo_liquido=calculo['sueldo_liquido']
                )

                # Crear los detalles de Haberes
                for haber_data in calculo['haberes']:
                    DetalleHaber.objects.create(liquidacion=liquidacion, **haber_data)

                # Crear los detalles de Descuentos
                for descuento_data in calculo['descuentos']:
                    DetalleDescuento.objects.create(liquidacion=liquidacion, **descuento_data)

                #  ASIGNAR LA CLAVE FORÁNEA Y MARCAR VENTAS
                ventas_a_liquidar = calculo.get('ventas_periodo')
                if ventas_a_liquidar:
                    for venta in ventas_a_liquidar:
                        venta.liquidacion = liquidacion  # <-- Asignamos la Liquidacion FK
                        venta.liquidada = True          # <-- Marcamos como liquidada
                        venta.save()                    # <-- Guardamos el cambio en la BD
                
                #  Redirección al historial con mensaje de éxito
                messages.success(request, f'Liquidación para {trabajador.username} generada con éxito para {mes}/{ano}.')
 
                
                #  REDIRECCIÓN FINAL: 
                return redirect('generacion_liquidacion_rrhh') 
                
        except Exception as e:
            messages.error(request, f'Ocurrió un error al generar la liquidación: {e}')           
            # Si falla, redireccionamos de vuelta al formulario de generación
            return redirect('generacion_liquidacion_rrhh')
        
    
    # Resto del código GET para renderizar el formulario
    liquidaciones_recientes = Liquidacion.objects.select_related('trabajador').order_by('-fecha_emision')[:10]
    
    context = {
        'trabajadores': trabajadores,
        'liquidaciones_recientes': liquidaciones_recientes,
        'meses': range(1, 13),
        'anos': range(datetime.date.today().year - 1, datetime.date.today().year + 1),
    }
    return render(request, 'temRrhh/generacion_liquidacion.html', context)
    
@login_required
def firmar_liquidacion(request, liquidacion_id):
    liquidacion = get_object_or_404(Liquidacion, id=liquidacion_id)
    
    # 1. Seguridad: Solo el trabajador dueño puede firmar
    if liquidacion.trabajador != request.user:
        messages.error(request, "Acceso denegado. No tiene permiso para firmar esta liquidación.")
        return redirect('ver_liquidacion_detalle', liquidacion_id=liquidacion_id)

    # 2. **VALIDACIÓN CRÍTICA**: Requerir la firma digital antes de firmar
    # El campo firma_digital en CustomUser debe tener la imagen cargada
    if not request.user.firma_digital:
        messages.error(request, "Debe subir su firma digital en su perfil antes de aceptar la liquidación.")
        return redirect('perfil_usuario') # Redirige al perfil para subir la firma
        
    # 3. Procesar la firma y el cambio de estado
    if liquidacion.estado == 'PENDIENTE_FIRMA':
        liquidacion.estado = 'FIRMADA'
        liquidacion.fecha_firma = datetime.datetime.now()
        liquidacion.save()
        messages.success(request, "¡Liquidación firmada y aceptada con éxito!")
    else:
        messages.warning(request, f"La liquidación ya está en estado '{liquidacion.get_estado_display()}'.")
        
    # Redirigir de vuelta al detalle de la liquidación
    return redirect('ver_liquidacion_detalle', liquidacion_id=liquidacion_id)

@login_required
def ver_liquidacion_detalle(request, liquidacion_id):
    # Usamos select_related para optimizar la consulta del trabajador
    liquidacion = get_object_or_404(Liquidacion.objects.select_related('trabajador'), id=liquidacion_id)
    
    # Permisos: Solo el trabajador o RRHH pueden ver la liquidación
    dept = getattr(request.user, 'departamento', '').lower()
    if request.user != liquidacion.trabajador and dept != 'rrhh':
        messages.error(request, 'No tienes permiso para ver esta liquidación.')
        return redirect('home')

    # Obtenemos los ítems relacionados (asumiendo que 'haberes' y 'descuentos' son los related_names)
    haberes_detalle = liquidacion.haberes_detalle.all()
    descuentos_detalle = liquidacion.descuentos_detalle.all()

    context = {
        'liquidacion': liquidacion,
        'haberes_detalle': haberes_detalle,
        'descuentos_detalle': descuentos_detalle,  
        
    }
    
    return render(request, 'temTrabajador/liquidacion_detalle.html', context)



@login_required
def liquidacion(request):
    """
    Muestra el historial de liquidaciones del trabajador autenticado.
    """
    # Obtener el historial de liquidaciones del usuario actual
    historial = Liquidacion.objects.filter(
        trabajador=request.user
    ).order_by('-periodo_ano', '-periodo_mes')

    data = {
        'historial_liquidaciones': historial,
        'liquidacion_actual': historial.first() if historial else None
    }
    
    # La plantilla del trabajador (ajústala si la tienes en 'temTrabajador/liquidacion.html')
    return render(request, 'temTrabajador/liquidacion.html', data)

#PDF

@login_required
def generar_liquidacion_pdf(request, liquidacion_id):
    """
    Genera el PDF de una liquidación específica utilizando xhtml2pdf (pisa).
    """
    # Obtener la liquidación y seguridad
    liquidacion = get_object_or_404(Liquidacion, id=liquidacion_id)
    
    if request.user != liquidacion.trabajador and request.user.departamento.lower() != 'rrhh':
        return HttpResponse("Acceso denegado.", status=403)

    # OBTENER LOS DETALLES (ESTO ES LO QUE FALTABA)
    haberes_detalle = DetalleHaber.objects.filter(liquidacion=liquidacion)
    descuentos_detalle = DetalleDescuento.objects.filter(liquidacion=liquidacion)
    
    # Prepara las variables de estado
    estado_bd = liquidacion.estado 
    estado_slug = estado_bd.lower().replace('_', '-').replace(' ', '-') 
    estado_display = liquidacion.get_estado_display() 

    # 3. Definir los datos para la plantilla PDF (contexto)
    context = {
        'liquidacion': liquidacion,
        'trabajador': liquidacion.trabajador,
        'now': datetime.datetime.now(), 
        'datos_empresa': {
            'nombre': 'TiCaShop S.A.',
            'rut': '76.815.092-3',
            'direccion': 'AV. Del Valle Norte 937 OF 357, HUECHURABA, SANTIAGO'
        },
        'estado_display': estado_display,
        'estado_slug': estado_slug, 
        
        # ¡ESTAS VARIABLES ALIMENTAN LAS TABLAS DEL PDF!
        'haberes_detalle': haberes_detalle,
        'descuentos_detalle': descuentos_detalle,
        'settings': settings,
        'base_url': request.build_absolute_uri('/')
    }
    
    # 4. Renderizar la plantilla HTML para PDF
    html_string = render_to_string('temTrabajador/liquidacion_pdf.html', context)
    
    # 5. Generar el PDF usando xhtml2pdf (pisa)
    result = BytesIO()
    
    pisa_status = pisa.CreatePDF(
        html_string, 
        dest=result,
        link_callback=fetch_resources  
    )
    
    # Devolver la respuesta HTTP
    if not pisa_status.err:
        response = HttpResponse(result.getvalue(), content_type='application/pdf')
        nombre_archivo = f'liquidacion_{liquidacion.periodo_mes}_{liquidacion.periodo_ano}_{liquidacion.trabajador.username}.pdf'
        response['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'
        return response
    
    # Si hay errores
    messages.error(request, f"Error al generar el PDF: {pisa_status.err}")
    return redirect('liquidacion')



@login_required
def perfil_usuario(request):
    """
    Vista para que el usuario suba y edite su firma digital.
    """
    
    if request.method == 'POST':
        # Instanciamos el formulario con los datos POST y los archivos FILES
        # request.FILES es esencial para recibir la imagen
        form = FirmaForm(request.POST, request.FILES, instance=request.user) 
        
        if form.is_valid():
            form.save()
            messages.success(request, '¡Firma digital actualizada correctamente!')
            return redirect('perfil_usuario') # Redirigir a la misma página
        else:
            messages.error(request, 'Hubo un error al subir la firma.')
            
    else:
        # Si es GET, mostramos el formulario con los datos actuales
        form = FirmaForm(instance=request.user)
        
    context = {
        'form': form
    }
    return render(request, 'temTrabajador/perfil.html', context)
#------------------------
#fin modulo liquidacion
#------------------------

#rrhh
def administracionRrhh(request):
    user = request.user
    total_usuarios = CustomUser.objects.count()
    vac_pendientes = Vacaciones.objects.filter(estado='PENDIENTE').count()
    liqu_firmar = Liquidacion.objects.filter(estado='PENDIENTE_FIRMA').count()
    sug_realizadas = Sugerencia.objects.count()
    ventas_realizadas = Venta.objects.count()

    data = {
        'total_usuarios': total_usuarios,
        'vac_pendientes': vac_pendientes,
        'liqu_firmar': liqu_firmar,
        'sug_realizadas': sug_realizadas,
        'ventas_realizadas': ventas_realizadas,
        
        'user': user,

    }
    return render(request, 'temRrhh/administracion.html', data)


@login_required
def asistenciaRrhh(request):
    hora_actual = datetime.datetime.now().strftime("%H:%M")
    asistencia = Asistencia.objects.select_related('trabajador').order_by('-fecha', '-hora_entrada')
    data = {"hora": hora_actual, 'historial': asistencia}
    return render(request, 'temTrabajador/asistencia.html', data)



def liquidacionRrhh(request):
    data = {}
    return render(request, 'temTrabajador/liquidacion.html', data)
"""
def reportesRrhh(request):
    data = {}
    return render(request, 'temRrhh/reportes.html', data)
"""

#ASISTENCIA 

@login_required
def ver_asistencia(request):
    # Mostrar solo los registros del usuario autenticado
    hora = datetime.datetime.now().strftime("%H:%M")
    asistencia = Asistencia.objects.filter(trabajador=request.user).order_by('-fecha', '-hora_entrada')
    data = {'historial': asistencia
            , 'hora': hora}
    return render(request, "temTrabajador/asistencia.html", data)


@login_required
def ver_asistencia_usuario(request, user_id):
    """Ver la asistencia de un usuario por id.
    - Si el usuario pertenece al departamento 'rrhh', puede ver cualquier id.
    - Si no, sólo puede ver su propio id.
    """
    dept = getattr(request.user, 'departamento', '') or ''

    # Si el requestor no es de RRHH y solicita otro id, denegar
    if dept.lower() != 'rrhh' and request.user.id != user_id:
        messages.error(request, 'No tienes permiso para ver la asistencia de otros usuarios.')
        return redirect('asistencia')

    # Obtener el usuario objetivo
    try:
        objetivo = CustomUser.objects.get(id=user_id)
    except CustomUser.DoesNotExist:
        messages.error(request, 'Usuario no encontrado.')
        return redirect('asistencia')

    asistencia = Asistencia.objects.filter(trabajador=objetivo).order_by('-fecha', '-hora_entrada')
    data = {'historial': asistencia, 'target_user': objetivo}
    return render(request, "temTrabajador/asistencia.html", data)

@login_required
def marcar_entrada(request):  #arreglar para marcar una solo vez por dia
    if request.method == 'POST':
        ahora = datetime.datetime.now()
        fecha_hoy = ahora.date()
        usuario = request.user
        

        # Verificar si ya existe una entrada para este usuario hoy
        if Asistencia.objects.filter(trabajador=usuario, fecha=fecha_hoy).exists():
            messages.warning(request, 'Ya has registrado tu entrada el día de hoy.')
        else:
            # Crear una nueva instancia de Asistencia, asociándola con el usuario.
            # El campo en el modelo es 'trabajador' y 'hora_entrada' es un DateTimeField.
            asistencia = Asistencia(trabajador=usuario, fecha=fecha_hoy, hora_entrada=ahora)
            asistencia.save()
            messages.success(request, f'Entrada registrada a las {ahora.strftime("%H:%M:%S")}.')
    else:
        messages.warning(request, 'Esta acción solo se puede realizar a través de un método POST.')

    return redirect('asistencia')

@login_required
def marcar_salida(request):
    if request.method == 'POST':
        ahora = datetime.datetime.now()
        fecha_hoy = ahora.date()
        usuario = request.user

        # Buscar la última entrada del día para el usuario que no tenga hora de salida registrada.
        asistencia_para_salir = Asistencia.objects.filter(
            trabajador=usuario,
            fecha=fecha_hoy,
            hora_salida__isnull=True
        ).first()

        if asistencia_para_salir:
            asistencia_para_salir.hora_salida = ahora
            asistencia_para_salir.save()
            messages.success(request, f'Salida registrada a las {ahora.strftime("%H:%M:%S")}.')
        else:
            messages.error(request, 'No se encontró una entrada pendiente de marcar salida para hoy.')
    else:
        messages.warning(request, 'Esta acción solo se puede realizar a través de un método POST.')

    return redirect('asistencia')


#VACACIONES
# Función Auxiliar 1: Calcular días hábiles entre dos fechas (sin contar fines de semana)
def calcular_dias_habiles(fecha_inicio, fecha_fin):
    # Puedes usar workalendar si la instalaste, o una lógica simple:
    
    # Lógica simple (solo excluye sábados y domingos):
    dias_habiles = 0
    fecha_actual = fecha_inicio
    
    while fecha_actual <= fecha_fin:
        # 5 = Sábado, 6 = Domingo
        if fecha_actual.weekday() < 5: 
            dias_habiles += 1
        fecha_actual += datetime.timedelta(days=1)
        
    return dias_habiles

# Función Auxiliar 2: Calcular días disponibles basados en antigüedad
def obtener_saldo_vacaciones(user):
    # Aquí puedes implementar la lógica de acumulación de días por año de servicio
    
    # EJEMPLO: 15 días base + 1 día extra por cada 3 años de servicio.
    DIAS_BASE = 15
    DIAS_POR_ANTIGUEDAD = 1
    ANOS_PARA_EXTRA = 3
    
    # Calcula la antigüedad del usuario
    hoy = datetime.date.today()
    antiguedad_dias = (hoy - user.date_joined.date()).days
    antiguedad_anos = antiguedad_dias // 365
    
    dias_extra = antiguedad_anos // ANOS_PARA_EXTRA * DIAS_POR_ANTIGUEDAD
    saldo_total = DIAS_BASE + dias_extra
    
    # Restar días ya aprobados
    dias_usados = Vacaciones.objects.filter(
        usuario=user, 
        estado='APROBADA'
    ).aggregate(models.Sum('dias_solicitados'))['dias_solicitados__sum'] or 0
    
    dias_disponibles = saldo_total - dias_usados
    
    return saldo_total, dias_disponibles
# Función auxiliar para xhtml2pdf (pisa) para manejar rutas de recursos.
def fetch_resources(uri, rel):
    """
    Convierte URLs de templates (STATIC/MEDIA) a rutas de archivos reales para xhtml2pdf.
    """
    
    # 1. Archivos estáticos (CSS, logos)
    if uri.startswith(settings.STATIC_URL):
        path = os.path.join(settings.STATIC_ROOT, uri.replace(settings.STATIC_URL, ""))
    
    # 2. Archivos subidos (LA FIRMA)
    elif uri.startswith(settings.MEDIA_URL):
        # Usamos MEDIA_ROOT para obtener la ruta física de la imagen de la firma
        path = os.path.join(settings.MEDIA_ROOT, uri.replace(settings.MEDIA_URL, ""))
        
    # 3. Si no es STATIC ni MEDIA, asume que es una ruta local.
    else:
        path = os.path.join(settings.BASE_DIR, uri)

    # Si la ruta existe, la devuelve; si no, devuelve el URI original (o levanta un error).
    if not os.path.isfile(path):
        # Esto es solo para debugging si la imagen no se carga
        print(f"DEBUG: Archivo no encontrado en: {path}") 
        return uri

    return path

# ----------------------------------------------------
# 2. VISTA DE VACACIONES (TRABAJADOR) 
# ----------------------------------------------------

@login_required 
def vacaciones(request):
    """Permite al trabajador solicitar vacaciones y ver su historial/saldo."""
    user = request.user
    
    # 1. Obtener saldo actual
    try:
        saldo_total, dias_disponibles = obtener_saldo_vacaciones(user)
    except Exception:
        saldo_total, dias_disponibles = 0, 0
    
    if request.method == 'POST':
        fecha_inicio_str = request.POST.get('fecha_inicio')
        fecha_fin_str = request.POST.get('fecha_fin')
        comentario = request.POST.get('comentario')

        # Validación de existencia de datos
        if not fecha_inicio_str or not fecha_fin_str:
            messages.error(request, 'Debes seleccionar tanto la fecha de inicio como la de fin.')
            return redirect('vacaciones')
        
        try:
            # Conversión de fechas usando el formato estándar de HTML input type="date"
            fecha_inicio = datetime.datetime.strptime(fecha_inicio_str, '%Y-%m-%d').date()
            fecha_fin = datetime.datetime.strptime(fecha_fin_str, '%Y-%m-%d').date()
        except ValueError:
            messages.error(request, 'El formato de fecha no es válido.')
            return redirect('vacaciones')
            
        # Lógica de validación de fechas y saldo
        if fecha_inicio > fecha_fin:
            messages.error(request, 'La fecha de inicio no puede ser posterior a la fecha de fin.')
            return redirect('vacaciones')

        dias_solicitados = calcular_dias_habiles(fecha_inicio, fecha_fin)
        
        if dias_solicitados <= 0:
            messages.error(request, 'La solicitud debe incluir al menos un día hábil (Lunes a Viernes).')
        elif dias_solicitados > dias_disponibles:
            messages.error(request, f'No tienes suficientes días disponibles. Solicitas {dias_solicitados}, tienes {dias_disponibles}.')
        else:
            # Creación de la solicitud
            Vacaciones.objects.create(
                usuario=user,
                fecha_inicio=fecha_inicio,
                fecha_fin=fecha_fin,
                dias_solicitados=dias_solicitados,
                comentario=comentario
            )
            messages.success(request, 'Solicitud de vacaciones enviada para aprobación.')
        
        return redirect('vacaciones')
            
    # Datos para el renderizado (GET)
    solicitudes_historial = Vacaciones.objects.filter(usuario=user).order_by('-fecha_solicitud')
    
    data = {
        'dias_disponibles': dias_disponibles, 
        'saldo_total': saldo_total,
        'solicitudes': solicitudes_historial
    }
    return render(request, 'temTrabajador/vacaciones.html', data)


# ----------------------------------------------------
# 3. FUNCIONES DE CÁLCULO AUXILIARES (Vacaciones)
# ----------------------------------------------------

def calcular_dias_habiles(fecha_inicio, fecha_fin):
    """Calcula el número de días hábiles (Lunes a Viernes) entre dos fechas, inclusivas."""
    dias_habiles = 0
    fecha_actual = fecha_inicio
    
    # Itera día por día hasta la fecha de fin
    while fecha_actual <= fecha_fin:
        if fecha_actual.weekday() < 5: # 0=Lunes, 4=Viernes. 5=Sábado, 6=Domingo
            dias_habiles += 1
        fecha_actual += timedelta(days=1)
        
    return dias_habiles

def obtener_saldo_vacaciones(user):
    """Calcula el saldo total de días de vacaciones acumulados y disponibles para un usuario."""
    
    # Constantes de negocio (ajustables según la legislación local, ej. Chile)
    DIAS_POR_MES = 1.25 
    DIAS_PROGRESIVOS_POR_PERIODO = 1
    ANOS_PERIODO_PROGRESIVO = 3

    hoy = datetime.date.today()

    # Obtener fecha de ingreso (prioriza campos específicos, usa date_joined como fallback)
    fecha_ingreso = None
    if hasattr(user, 'fecha_ingreso_rrhh') and getattr(user, 'fecha_ingreso_rrhh'):
        fecha_ingreso = getattr(user, 'fecha_ingreso_rrhh')
    elif hasattr(user, 'fecha_ingreso') and getattr(user, 'fecha_ingreso'):
        fecha_ingreso = getattr(user, 'fecha_ingreso')
    elif hasattr(user, 'date_joined') and getattr(user, 'date_joined'):
        try:
            fecha_ingreso = user.date_joined.date()
        except Exception:
            fecha_ingreso = None

    if fecha_ingreso is None:
        fecha_ingreso = hoy # Antigüedad 0
    
    # Asegurar que sea tipo date, no datetime
    if isinstance(fecha_ingreso, datetime.datetime):
        fecha_ingreso = fecha_ingreso.date()

    # 1. Acumulación Base (Días por mes trabajado)
    antiguedad_dias = max((hoy - fecha_ingreso).days, 0)
    meses_trabajados = int(antiguedad_dias / 30.44) 
    dias_base_acumulados = meses_trabajados * DIAS_POR_MES

    # 2. Acumulación Progresiva (Días por años completos de servicio)
    antiguedad_anos_completos = antiguedad_dias // 365
    dias_progresivos = (antiguedad_anos_completos // ANOS_PERIODO_PROGRESIVO) * DIAS_PROGRESIVOS_POR_PERIODO

    saldo_total = round(dias_base_acumulados + dias_progresivos)

    # 3. Días Usados (restar solo los APROBADOS)
    try:
        dias_usados = Vacaciones.objects.filter(
            usuario=user,
            estado='APROBADA'
        ).aggregate(Sum('dias_solicitados'))['dias_solicitados__sum'] or 0
    except Exception:
        dias_usados = 0 # Falla segura

    dias_disponibles = saldo_total - dias_usados
    return saldo_total, dias_disponibles


# ----------------------------------------------------
# 4. VISTAS DE ADMINISTRACIÓN DE RRHH (VACACIONES)
# ----------------------------------------------------
def _is_rrhh(user):
    """Verifica si el usuario está autenticado y tiene el departamento 'RRHH'."""
    return user.is_authenticated and getattr(user, 'departamento', '').lower() == 'rrhh'

@login_required
def administracion_vacaciones(request): # Nueva vista para la lista de pendientes
    """Muestra todas las solicitudes de vacaciones pendientes para aprobación/rechazo (Solo RRHH)."""
    if not _is_rrhh(request.user):
        messages.error(request, 'Acceso denegado. Solo personal de RRHH puede administrar solicitudes de vacaciones.')
        return redirect('home')
    
    # Obtener todas las solicitudes pendientes y las ya procesadas para visualización completa
    solicitudes = Vacaciones.objects.select_related('usuario').order_by('-fecha_solicitud')
    
    data = {'solicitudes': solicitudes}
    # Redirige al template que crearemos en el Paso 3
    return render(request, 'temRrhh/administracion_vacaciones.html', data)

@login_required
@require_POST
def aprobar_solicitud(request, pk):
    """Permite al Encargado de RRHH aprobar una solicitud de vacaciones (desde la interfaz)."""
    if not _is_rrhh(request.user):
        messages.error(request, 'Permiso denegado.')
        return redirect('home')

    # Buscamos la solicitud (pk) y nos aseguramos que esté PENDIENTE
    solicitud = get_object_or_404(Vacaciones, pk=pk)
    
    if solicitud.estado == 'PENDIENTE':
        solicitud.estado = 'APROBADA'
        solicitud.fecha_aprobacion = timezone.now().date()
        solicitud.razon_rechazo = None # Limpiamos si hay alguna razón anterior
        solicitud.save()
        messages.success(request, f"La solicitud de {solicitud.usuario.username} ha sido APROBADA.")
    else:
        messages.warning(request, "La solicitud ya ha sido procesada.")
        
    # Redirigimos a la vista de administración para que el usuario siga gestionando
    return redirect('administracion_vacaciones')

@login_required
@require_POST
def rechazar_solicitud(request, pk):
    """Permite al Encargado de RRHH rechazar una solicitud de vacaciones (desde la interfaz)."""
    if not _is_rrhh(request.user):
        messages.error(request, 'Permiso denegado.')
        return redirect('home')

    solicitud = get_object_or_404(Vacaciones, pk=pk)
    
    if solicitud.estado == 'PENDIENTE':
        # Opcionalmente, puedes capturar la razón_rechazo de un campo oculto o un modal
        razon = request.POST.get('razon_rechazo', 'Rechazo sin justificación.')
        
        solicitud.estado = 'RECHAZADA'
        solicitud.fecha_aprobacion = timezone.now().date() # Usamos el campo existente para registrar la fecha de respuesta
        solicitud.razon_rechazo = razon
        solicitud.save()
        messages.error(request, f"La solicitud de {solicitud.usuario.username} ha sido RECHAZADA.")
    else:
        messages.warning(request, "La solicitud ya ha sido procesada.")
        
    return redirect('administracion_vacaciones')

#SUGERENCIAS
def crear_sugerencia(request):
    if request.method == 'POST':
        nombre = request.POST.get('nombre')
        correo = request.POST.get('correo')
        sugerencia_texto = request.POST.get('sugerencia')

        if nombre and correo and sugerencia_texto:
            sugerencia = Sugerencia(
                usuario=request.user if request.user.is_authenticated else None,
                nombre=nombre,
                correo=correo,
                sugerencia=sugerencia_texto
            )
            sugerencia.save()
            messages.success(request, '¡Gracias! Tu sugerencia ha sido enviada correctamente.')
            return redirect('sugerencias')
        else:
            messages.error(request, 'Por favor completa todos los campos.')
    
    return render(request, 'temTrabajador/sugerencias.html')

#Vista trabajador
@login_required
def descargar_mis_vacaciones_pdf(request):
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="mis_vacaciones_{request.user.username}.pdf"'

    doc = SimpleDocTemplate(response, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    elements.append(Paragraph(f"Comprobante de Vacaciones - {request.user.get_full_name()}", styles['Title']))
    
    # IMPORTANTE: Aquí filtramos por el usuario identificado
    data = [['ID', 'Fecha Inicio', 'Fecha Fin', 'Días', 'Estado']]
    mis_solicitudes = Vacaciones.objects.filter(usuario=request.user).order_by('-fecha_inicio')

    for s in mis_solicitudes:
        data.append([s.id, s.fecha_inicio, s.fecha_fin, s.dias_solicitados, s.estado])

    style = TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#4CAF50')), # Verde para el trabajador
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
    ])
    
    table = Table(data)
    table.setStyle(style)
    elements.append(table)
    doc.build(elements)
    return response


    #Vista admin
def descargar_reporte_vacaciones(request):
    # Creamos el objeto de respuesta con el tipo de contenido para pdf
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="reporte_vacaciones.csv"'

    writer = csv.writer(response)
    # Encabezados basados en tu modelo
    writer.writerow(['ID', 'Usuario', 'Fecha Inicio', 'Fecha Fin', 'Días', 'Estado', 'Fecha Aprobación'])

    # Obtenemos las solicitudes (puedes filtrar por fecha si lo deseas)
    solicitudes = Vacaciones.objects.all()

    for sol in solicitudes:
        writer.writerow([
            sol.pk, 
            sol.usuario.username, 
            sol.fecha_inicio, 
            sol.fecha_fin, 
            sol.dias_solicitados, 
            sol.estado, 
            sol.fecha_aprobacion
        ])

    return response

#DESCARGAS DE REPORTES
def descargar_reporte_vacaciones_pdf(request):
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_vacaciones_02024.pdf"'

    doc = SimpleDocTemplate(response, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    # Título del documento
    elements.append(Paragraph("TiCaShop - Reporte Histórico de Vacaciones", styles['Title']))
    
    # Datos extraídos de tus modelos
    data = [['ID', 'Empleado', 'Fecha Inicio', 'Fecha Fin', 'Estado']]
    solicitudes = Vacaciones.objects.all().order_by('-fecha_inicio')

    for s in solicitudes:
        data.append([s.id, s.usuario.username, s.fecha_inicio, s.fecha_fin, s.estado])

    # Estilo de tabla acorde a tu diseño azul
    style = TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
    ])
    
    table = Table(data)
    table.setStyle(style)
    elements.append(table)
    doc.build(elements)
    return response

def descargar_reporte_asistencia_pdf(request):
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_asistencia_02024.pdf"'

    doc = SimpleDocTemplate(response, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    # Título del documento
    elements.append(Paragraph("TiCaShop - Reporte Histórico de Asistencia", styles['Title']))
    
    # Datos extraídos de tus modelos
    data = [['fecha', 'hora_entrada', 'hora_salida', 'trabajador_id']]
    solicitudes = Asistencia.objects.all().order_by('fecha')

    for s in solicitudes:
        data.append([s.fecha, s.hora_entrada, s.hora_salida, s.trabajador_id])

    # Estilo de tabla acorde a tu diseño azul
    style = TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
    ])
    
    table = Table(data)
    table.setStyle(style)
    elements.append(table)
    doc.build(elements)
    return response

def descargar_reporte_liquidaciones_pdf(request):
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="reporte_liquidaciones_02024.pdf"'

    doc = SimpleDocTemplate(response, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    # Título del documento
    elements.append(Paragraph("TiCaShop - Reporte Histórico de Liquidaciones", styles['Title']))
    
    # Datos extraídos de tus modelos
    data = [['periodo_ano', 'periodo_mes', 'total_haberes','total_descuentos', 'sueldo_liquido',  'trabajador_id']]
    solicitudes = Liquidacion.objects.all().order_by('fecha_emision')

    for s in solicitudes:
        data.append([s.periodo_ano, s.periodo_mes, s.total_haberes, s.total_descuentos, s.sueldo_liquido, s.trabajador_id])

    # Estilo de tabla acorde a tu diseño azul
    style = TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
    ])
    
    table = Table(data)
    table.setStyle(style)
    elements.append(table)
    doc.build(elements)
    return response

#MODULO REPORTES

#def reportesRrhh(request):

    usuarios = CustomUser.objects.order_by('username')

    meses = [
        (1, "Enero"), (2, "Febrero"), (3, "Marzo"), (4, "Abril"),
        (5, "Mayo"), (6, "Junio"), (7, "Julio"), (8, "Agosto"),
        (9, "Septiembre"), (10, "Octubre"), (11, "Noviembre"), (12, "Diciembre"),
    ]

    if getattr(request.user, 'departamento', '').lower() != 'rrhh':
        messages.error(request, 'No tienes permiso.')
        return redirect('home')

    # Valores por defecto (GET seguro)
    tipo = None
    mes = None
    ano = None
    reporte_asistencia = None
    reporte_liquidaciones = None

    if request.method == 'POST':
        tipo = request.POST.get('tipo')
        mes = (request.POST.get('mes'))
        ano = (request.POST.get('ano'))
        accion = request.POST.get('accion')

        # ======================
        # ASISTENCIA
        # ======================
        if tipo == 'asistencia':
            qs = Asistencia.objects.filter(
                fecha__month=mes,
                fecha__year=ano
            ).select_related('trabajador').order_by('fecha')

            if accion == 'exportar':
                wb = Workbook()
                ws = wb.active
                ws.title = "Asistencia"

                ws.append(["Trabajador", "Fecha", "Entrada", "Salida"])

                for a in qs:
                    ws.append([
                        a.trabajador.username,
                        a.fecha.strftime("%d-%m-%Y"),
                        a.hora_entrada.strftime("%H:%M") if a.hora_entrada else "",
                        a.hora_salida.strftime("%H:%M") if a.hora_salida else "",
                    ])

                response = HttpResponse(
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
                response["Content-Disposition"] = (
                    f'attachment; filename=asistencia_{mes}_{ano}.xlsx'
                )

                wb.save(response)
                return response

            reporte_asistencia = qs

        # ======================
        # LIQUIDACIONES
        # ======================
        elif tipo == 'liquidaciones':
            qs = Liquidacion.objects.filter(
                periodo_mes=mes,
                periodo_ano=ano
            ).select_related('trabajador')

            if accion == 'exportar':
                wb = Workbook()
                ws = wb.active
                ws.title = "Liquidaciones"

                ws.append([
                    "Trabajador",
                    "Haberes",
                    "Descuentos",
                    "Líquido"
                ])

                for l in qs:
                    ws.append([
                        l.trabajador.username,
                        l.total_haberes,
                        l.total_descuentos,
                        l.sueldo_liquido,
                    ])

                response = HttpResponse(
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
                response["Content-Disposition"] = (
                    f'attachment; filename=liquidaciones_{mes}_{ano}.xlsx'
                )

                wb.save(response)
                return response 

            reporte_liquidaciones = qs

   
    current_year = datetime.datetime.now().year
    anos = range(2023, current_year + 2)

    # luego incluye estas variables en el context:
    context = ({
        'usuarios': usuarios,
        'meses': meses,
        'anos': anos,
    })

    return render(request, 'temRrhh/reportes.html', context)
@login_required
def reportesRrhh(request):
    usuarios = CustomUser.objects.order_by('username')

    fecha = datetime.datetime.now()

    meses = [
        (1, "Enero"), (2, "Febrero"), (3, "Marzo"), (4, "Abril"),
        (5, "Mayo"), (6, "Junio"), (7, "Julio"), (8, "Agosto"),
        (9, "Septiembre"), (10, "Octubre"), (11, "Noviembre"), (12, "Diciembre"),
    ]

    current_year = datetime.datetime.now().year
    anos = range(2023, current_year + 2)

    # luego incluye estas variables en el context:
    context= ({
        'usuarios': usuarios,
        'meses': meses,
        'anos': anos,
        'fecha': fecha,
    })

    return render(request, 'temRrhh/reportes.html', context)


def grafico_asistencia(request, mes, ano):
    qs = Asistencia.objects.filter(
        fecha__month=mes,
        fecha__year=ano
    )

    dias = [a.fecha.day for a in qs]
    conteo = Counter(dias)

    fig, ax = plt.subplots(figsize=(6, 3))
    ax.bar(conteo.keys(), conteo.values())
    ax.set_title("Asistencias por día")
    ax.set_xlabel("Día del mes")
    ax.set_ylabel("Cantidad")

    buffer = BytesIO()
    plt.tight_layout()
    plt.savefig(buffer, format="png")
    plt.close(fig)

    buffer.seek(0)
    return HttpResponse(buffer.getvalue(), content_type="image/png")



def descargar_reporte_vacaciones_pdf3(request):
    # Nombre de archivo dinámico con fecha actual
    #hoy = datetime.now().strftime("%Y%m%d")
    hoy = datetime.datetime.now().today().strftime("%Y%m%d")
    filename = f"reporte_vacaciones_{hoy}.pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # Documento con márgenes cómodos
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Vacaciones",
        author="TiCaShop LATAM"
    )

    # Estilos
    styles = getSampleStyleSheet()
    # Si registraste DejaVuSans, aplica 'fontName': 'DejaVuSans'
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Title'],
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#1A237E'),  # Azul profundo
        alignment=1,  # centro
        spaceAfter=12,
    )
    subtitle_style = ParagraphStyle(
        'Subtitle',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#455A64'),  # gris azulado
        alignment=1,
        spaceAfter=12,
    )
    header_cell_style = ParagraphStyle(
        'HeaderCell',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.whitesmoke,
        alignment=1,  # centro
    )
    cell_style_center = ParagraphStyle(
        'CellCenter',
        parent=styles['Normal'],
        fontSize=9,
        alignment=1,
        leading=12,
        spaceAfter=2,
    )
    cell_style_left = ParagraphStyle(
        'CellLeft',
        parent=styles['Normal'],
        fontSize=9,
        alignment=0,
        leading=12,
        spaceAfter=2,
    )

    elements = []

    # Título y subtítulo
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Vacaciones", title_style))
    elements.append(Paragraph(f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    elements.append(Spacer(1, 6))

    # Datos
    data = []
    # Encabezados con Paragraph para estilo
    headers = [
        #Paragraph("ID", header_cell_style),
        Paragraph("Empleado", header_cell_style),
        Paragraph("Fecha Inicio", header_cell_style),
        Paragraph("Fecha Fin", header_cell_style),
        Paragraph("Estado", header_cell_style),
    ]
    data.append(headers)

    solicitudes = Vacaciones.objects.all().order_by('-fecha_inicio')

    # Helper para formatear fechas
    def fmt_fecha(dt):
        try:
            return dt.strftime('%d/%m/%Y')
        except Exception:
            return str(dt) if dt else ''

    for s in solicitudes:
        empleado = s.usuario.get_full_name() or s.usuario.username
        fila = [
            #Paragraph(str(s.id), cell_style_center),
            Paragraph(empleado, cell_style_left),
            Paragraph(fmt_fecha(s.fecha_inicio), cell_style_center),
            Paragraph(fmt_fecha(s.fecha_fin), cell_style_center),
            Paragraph(str(s.estado), cell_style_center),
        ]
        data.append(fila)

    # Anchos de columna (ajusta según tu contenido)
    col_widths = [ 6.5*cm, 3.2*cm, 3.2*cm, 3*cm]

    table = Table(data, colWidths=col_widths, repeatRows=1)  # repeatRows repite header en cada página

    # Zebra striping para filas alternas (excepto encabezado)
    num_rows = len(data)
    zebra_styles = []
    for i in range(1, num_rows):
        bg_color = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg_color))

    # Estilo de tabla
    base_style = TableStyle([
        # Header
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),  # azul material
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),

        # Grid y líneas suaves
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),  # gris claro
        ('LINEBEFORE', (0, 0), (0, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),

        # Padding
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),

        # Alineaciones por columna
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # ID
        ('ALIGN', (1, 1), (1, -1), 'LEFT'),    # Empleado
        ('ALIGN', (2, 1), (3, -1), 'CENTER'),  # Fechas
        ('ALIGN', (4, 1), (4, -1), 'CENTER'),  # Estado

        # Header con bordes inferiores algo más marcados
        ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#B0BEC5')),
    ])

    table.setStyle(TableStyle(zebra_styles + base_style.getCommands()))
    elements.append(table)

    # Resumen (opcional)
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de solicitudes: {solicitudes.count()}", styles['Normal']))

    # Header y footer en cada página
    def _header_footer(canvas, doc):
        canvas.saveState()
        # Header
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc.leftMargin, doc.height + doc.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.height + doc.topMargin - 10,
                               "Reporte de Vacaciones")
        # Footer
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc.leftMargin, doc.bottomMargin - 10,
                          f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response


def descargar_reporte_asistencia_pdf2(request):
    # Nombre de archivo dinámico con fecha actual (similar al de Vacaciones)
    hoy = datetime.datetime.now().today().strftime("%Y%m%d")
    filename = f"reporte_asistencia_{hoy}.pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # Documento con márgenes cómodos y metadatos similares
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Asistencia",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()

    # Estilos (mismo look & feel que el reporte de Vacaciones)
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Title'],
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#1A237E'),  # Azul profundo
        alignment=1,  # centro
        spaceAfter=12,
    )
    subtitle_style = ParagraphStyle(
        'Subtitle',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#455A64'),  # gris azulado
        alignment=1,
        spaceAfter=12,
    )
    header_cell_style = ParagraphStyle(
        'HeaderCell',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.whitesmoke,
        alignment=1,  # centro
    )
    cell_style_center = ParagraphStyle(
        'CellCenter',
        parent=styles['Normal'],
        fontSize=9,
        alignment=1,
        leading=12,
        spaceAfter=2,
    )
    cell_style_left = ParagraphStyle(
        'CellLeft',
        parent=styles['Normal'],
        fontSize=9,
        alignment=0,
        leading=12,
        spaceAfter=2,
    )

    elements = []

    # Título y subtítulo
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Asistencia", title_style))
    elements.append(Paragraph(f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    elements.append(Spacer(1, 6))

    # Encabezados
    data = []
    headers = [
        Paragraph("Fecha", header_cell_style),
        Paragraph("Hora Entrada", header_cell_style),
        Paragraph("Hora Salida", header_cell_style),
        Paragraph("Trabajador", header_cell_style),
    ]
    data.append(headers)

    # Datos (orden descendente por fecha, similar a vacaciones)
    solicitudes = Asistencia.objects.all().order_by('-fecha')

    # Helpers de formato
    def fmt_fecha(d):
        try:
            return d.strftime('%d/%m/%Y') if d else ''
        except Exception:
            return str(d) if d else ''

    def fmt_hora(t):
        try:
            return t.strftime('%H:%M') if t else ''
        except Exception:
            return str(t) if t else ''

    if solicitudes.exists():
        for s in solicitudes:
            # Obtiene nombre del trabajador (FK) o muestra el id
            try:
                trabajador = getattr(s, 'trabajador', None)
                if trabajador:
                    trabajador_name = (trabajador.get_full_name() or trabajador.username or '').strip()
                else:
                    trabajador_name = str(getattr(s, 'trabajador_id', ''))
            except Exception:
                trabajador_name = str(getattr(s, 'trabajador_id', ''))

            fila = [
                Paragraph(fmt_fecha(s.fecha), cell_style_center),
                Paragraph(fmt_hora(s.hora_entrada), cell_style_center),
                Paragraph(fmt_hora(s.hora_salida), cell_style_center),
                Paragraph(trabajador_name, cell_style_left),
            ]
            data.append(fila)
    else:
        data.append([
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("No hay registros de asistencia.", cell_style_left),
        ])

    # Anchos de columna (alineados al contenido)
    col_widths = [3.0 * cm, 3.2 * cm, 3.2 * cm, 8.0 * cm]

    table = Table(data, colWidths=col_widths, repeatRows=1)  # Repetir header en cada página

    # Zebra striping
    num_rows = len(data)
    zebra_styles = []
    for i in range(1, num_rows):
        bg_color = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg_color))

    # Estilo base (igual paleta/material azul)
    base_style = TableStyle([
        # Header
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),

        # Grid y líneas suaves
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEBEFORE', (0, 0), (0, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),

        # Padding
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),

        # Alineaciones por columna
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # Fecha
        ('ALIGN', (1, 1), (1, -1), 'CENTER'),  # Entrada
        ('ALIGN', (2, 1), (2, -1), 'CENTER'),  # Salida
        ('ALIGN', (3, 1), (3, -1), 'LEFT'),    # Trabajador

        # Header con borde inferior
        ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#B0BEC5')),
    ])

    table.setStyle(TableStyle(zebra_styles + base_style.getCommands()))
    elements.append(table)

    # Resumen
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de registros: {solicitudes.count()}", styles['Normal']))

    # Header y footer en cada página (mismo patrón que Vacaciones)
    def _header_footer(canvas, doc_):
        canvas.saveState()
        # Header
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc_.leftMargin, doc_.height + doc_.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.height + doc_.topMargin - 10,
                               "Reporte de Asistencia")
        # Footer
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc_.leftMargin, doc_.bottomMargin - 10,
                          f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response

# Liquidaciones PDF con formato mejorado
def descargar_reporte_liquidaciones_pdf2(request):
    # Nombre de archivo dinámico con fecha actual (coherente con Vacaciones)
    hoy = datetime.datetime.now().today().strftime("%Y%m%d")
    filename = f"reporte_liquidaciones_{hoy}.pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # Documento con márgenes y metadatos (mismo look & feel)
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Liquidaciones",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()

    # Estilos consistentes con el reporte de Vacaciones
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Title'],
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#1A237E'),  # Azul profundo
        alignment=1,  # centro
        spaceAfter=12,
    )
    subtitle_style = ParagraphStyle(
        'Subtitle',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#455A64'),  # gris azulado
        alignment=1,
        spaceAfter=12,
    )
    header_cell_style = ParagraphStyle(
        'HeaderCell',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.whitesmoke,
        alignment=1,  # centro
    )
    cell_style_center = ParagraphStyle(
        'CellCenter',
        parent=styles['Normal'],
        fontSize=9,
        alignment=1,
        leading=12,
        spaceAfter=2,
    )
    cell_style_left = ParagraphStyle(
        'CellLeft',
        parent=styles['Normal'],
        fontSize=9,
        alignment=0,
        leading=12,
        spaceAfter=2,
    )

    elements = []

    # Título y subtítulo
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Liquidaciones", title_style))
    elements.append(Paragraph(f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    elements.append(Spacer(1, 6))

    # Encabezados
    data = []
    headers = [
        Paragraph("Año", header_cell_style),
        Paragraph("Mes", header_cell_style),
        Paragraph("Total Haberes", header_cell_style),
        Paragraph("Total Descuentos", header_cell_style),
        Paragraph("Sueldo Líquido", header_cell_style),
        Paragraph("Trabajador", header_cell_style),
    ]
    data.append(headers)

    # Query (orden descendente por fecha de emisión, similar a Vacaciones)
    solicitudes = Liquidacion.objects.all().order_by('-fecha_emision')

    # Helpers de formato (mes y moneda)
    def fmt_mes(m):
        # Acepta int o str; si es int intenta mapear a nombre, si no, muestra tal cual
        try:
            mi = int(m)
            meses = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
                     "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
            return meses[mi] if 1 <= mi <= 12 else str(m)
        except Exception:
            return str(m) if m is not None else ""

    def fmt_moneda(x):
        # Formato simple CLP: miles separados por punto, sin símbolo para evitar issues de fuente
        try:
            # Si viene Decimal/float/int
            valor = float(x) if x is not None else 0.0
            entero = int(round(valor))
            return f"{entero:,}".replace(",", ".")
        except Exception:
            return str(x) if x is not None else ""

    if solicitudes.exists():
        for s in solicitudes:
            # Nombre del trabajador (FK) o id si no disponible
            try:
                trabajador = getattr(s, 'trabajador', None)
                if trabajador:
                    trabajador_name = (trabajador.get_full_name() or trabajador.username or '').strip()
                else:
                    trabajador_name = str(getattr(s, 'trabajador_id', ''))
            except Exception:
                trabajador_name = str(getattr(s, 'trabajador_id', ''))

            fila = [
                Paragraph(str(s.periodo_ano), cell_style_center),
                Paragraph(fmt_mes(s.periodo_mes), cell_style_center),
                Paragraph(fmt_moneda(s.total_haberes), cell_style_center),
                Paragraph(fmt_moneda(s.total_descuentos), cell_style_center),
                Paragraph(fmt_moneda(s.sueldo_liquido), cell_style_center),
                Paragraph(trabajador_name, cell_style_left),
            ]
            data.append(fila)
    else:
        data.append([
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("No hay liquidaciones registradas.", cell_style_left),
        ])

    # Anchos de columnas (ajustados al contenido)
    col_widths = [2.2 * cm, 3.0 * cm, 3.8 * cm, 4.0 * cm, 4.2 * cm, 4.0 * cm]

    table = Table(data, colWidths=col_widths, repeatRows=1)  # Repetir header

    # Zebra striping
    num_rows = len(data)
    zebra_styles = []
    for i in range(1, num_rows):
        bg_color = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg_color))

    # Estilo base (igual que Vacaciones)
    base_style = TableStyle([
        # Header
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),

        # Grid y líneas suaves
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEBEFORE', (0, 0), (0, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),

        # Padding
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),

        # Alineaciones por columna
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),  # Año
        ('ALIGN', (1, 1), (1, -1), 'CENTER'),  # Mes
        ('ALIGN', (2, 1), (2, -1), 'CENTER'),  # Haberes
        ('ALIGN', (3, 1), (3, -1), 'CENTER'),  # Descuentos
        ('ALIGN', (4, 1), (4, -1), 'CENTER'),  # Líquido
        

        # Header con borde inferior marcado
        ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#B0BEC5')),
    ])
    table.setStyle(TableStyle(zebra_styles + base_style.getCommands()))
    elements.append(table)

    # Resumen (opcional)
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de solicitudes: {solicitudes.count()}", styles['Normal']))

    # Header y footer en cada página
    def _header_footer(canvas, doc):
        canvas.saveState()
        # Header
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc.leftMargin, doc.height + doc.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.height + doc.topMargin - 10,
                               "Reporte de Vacaciones")
        # Footer
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc.leftMargin, doc.bottomMargin - 10,
                          f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response



 #def descargar_reporte_asistencia_pdf_editable(request, user_id=None, mes=None, anio=None):
    # === Lectura de parámetros (path o querystring) ===
    def _to_int(value, default=None):
        try:
            return int(value)
        except Exception:
            return default

    now = datetime.now()
    uid = _to_int(user_id or request.GET.get('user') or request.GET.get('usuario') or request.GET.get('trabajador'),
                  default=None)
    month = _to_int(mes or request.GET.get('mes'), default=now.month)
    year = _to_int(anio or request.GET.get('anio'), default=now.year)

    # Normaliza mes (1..12)
    if not (1 <= month <= 12):
        month = now.month

    # === Nombre de archivo dinámico con el filtro ===
    filename = f"reporte_asistencia_{year:04d}{month:02d}"
    if uid is not None:
        filename += f"_user{uid}"
    filename += ".pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # === Documento (márgenes y metadatos) ===
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Asistencia",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Title'],
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#1A237E'),
        alignment=1,
        spaceAfter=12,
    )
    subtitle_style = ParagraphStyle(
        'Subtitle',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.HexColor('#455A64'),
        alignment=1,
        spaceAfter=12,
    )
    header_cell_style = ParagraphStyle(
        'HeaderCell',
        parent=styles['Normal'],
        fontSize=10,
        textColor=colors.whitesmoke,
        alignment=1,
    )
    cell_style_center = ParagraphStyle(
        'CellCenter',
        parent=styles['Normal'],
        fontSize=9,
        alignment=1,
        leading=12,
        spaceAfter=2,
    )
    cell_style_left = ParagraphStyle(
        'CellLeft',
        parent=styles['Normal'],
        fontSize=9,
        alignment=0,
        leading=12,
        spaceAfter=2,
    )

    elements = []

    # === Título y subtítulo con filtros ===
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Asistencia", title_style))

    # Construye texto de filtro (ej. Mes/Año y Usuario)
    filtro_txt = f"Mes: {month:02d}/{year}"
    if uid is not None:
        # Trata de obtener un nombre amigable del usuario a partir del queryset filtrado
        empleado_display = None
        # Aún no tenemos el queryset, así que lo calculamos con los filtros para leer un registro
        _qs_probe = Asistencia.objects.all()
        _qs_probe = _qs_probe.filter(fecha__year=year, fecha__month=month)
        _qs_probe = _qs_probe.filter(trabajador_id=uid)  # Cambia a 'usuario_id' si tu campo se llama así
        if _qs_probe.exists():
            try:
                emp = _qs_probe.first().trabajador  # si tu modelo usa 'trabajador' como FK
                empleado_display = (getattr(emp, 'get_full_name', lambda: '')() or
                                    getattr(emp, 'username', None) or
                                    str(uid))
            except Exception:
                empleado_display = str(uid)
        else:
            empleado_display = str(uid)
        filtro_txt += f" — Usuario: {empleado_display}"

    elements.append(Paragraph(f"{filtro_txt} • Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}", subtitle_style))
    elements.append(Spacer(1, 6))

    # === Encabezados de la tabla ===
    headers = [
        Paragraph("Fecha", header_cell_style),
        Paragraph("Hora Entrada", header_cell_style),
        Paragraph("Hora Salida", header_cell_style),
        Paragraph("Trabajador", header_cell_style),
    ]
    data = [headers]

    # === Query con filtros (usuario + mes/año) ===
    solicitudes = Asistencia.objects.all().order_by('fecha')
    solicitudes = solicitudes.filter(fecha__year=year, fecha__month=month)
    if uid is not None:
        solicitudes = solicitudes.filter(trabajador_id=uid)  # Si tu campo es 'usuario_id', ajusta aquí

    # === Helpers de formato ===
    def fmt_fecha(d):
        try:
            return d.strftime('%d/%m/%Y')
        except Exception:
            return str(d) if d else ''

    def fmt_hora(h):
        try:
            return h.strftime('%H:%M')
        except Exception:
            return '—' if not h else str(h)

    # === Construcción de filas ===
    for s in solicitudes:
        # Obtiene nombre del trabajador (full name -> username -> id)
        trabajador = None
        if hasattr(s, 'trabajador') and getattr(s, 'trabajador'):
            trabajador = (
                (getattr(s.trabajador, 'get_full_name', lambda: '')() or
                 getattr(s.trabajador, 'username', None) or
                 str(getattr(s.trabajador, 'id', s.trabajador_id)))
            )
        else:
            trabajador = str(getattr(s, 'trabajador_id', ''))

        fila = [
            Paragraph(fmt_fecha(s.fecha), cell_style_center),
            Paragraph(fmt_hora(s.hora_entrada), cell_style_center),
            Paragraph(fmt_hora(s.hora_salida), cell_style_center),
            Paragraph(trabajador, cell_style_left),
        ]
        data.append(fila)

    # Si no hay datos, muestra una fila “Sin registros”
    if len(data) == 1:
        data.append([
            Paragraph("Sin registros para los filtros seleccionados", cell_style_center),
            Paragraph("—", cell_style_center),
            Paragraph("—", cell_style_center),
            Paragraph("—", cell_style_center),
        ])

    # === Tabla y estilos (aplicados por separado) ===
    col_widths = [3.0*cm, 3.0*cm, 3.0*cm, 8.0*cm]
    table = Table(data, colWidths=col_widths, repeatRows=1)

    # Zebra striping
    zebra_styles = []
    for i in range(1, len(data)):
        bg = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg))

    base_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),

        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEBEFORE', (0, 0), (0, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),

        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),

        ('ALIGN', (0, 1), (2, -1), 'CENTER'),
        ('ALIGN', (3, 1), (3, -1), 'LEFT'),

        ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#B0BEC5')),
    ])

    table.setStyle(base_style)
    table.setStyle(TableStyle(zebra_styles))
    elements.append(table)

    # Resumen
    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de registros: {solicitudes.count()}", styles['Normal']))

    # Header / Footer
    def _header_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc.leftMargin, doc.height + doc.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.height + doc.topMargin - 10,
                               "Reporte de Asistencia")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc.leftMargin, doc.bottomMargin - 10,
                          f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, doc.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response



#DESCARGAR LIQUIDACIONES PDF CON FILTROS 
def descargar_reporte_liquidaciones_pdf2_editable(request):
    """
    Descarga el PDF de liquidaciones. Acepta filtros GET:
      - usuario: id del trabajador (trabajador_id)
      - mes: 1..12
      - ano: año (ej. 2024)
    Si no se envían, devuelve todas las liquidaciones.
    """

    def _to_int(v, default=None):
        try:
            return int(v)
        except Exception:
            return default

    # Lectura de filtros desde querystring
    uid = _to_int(request.GET.get('usuario') or request.GET.get('user') or request.GET.get('trabajador'), default=None)
    mes = _to_int(request.GET.get('mes'), default=None)
    ano = _to_int(request.GET.get('ano'), default=None)

    # Normaliza mes
    if mes is not None and not (1 <= mes <= 12):
        mes = None

    # Nombre de archivo dinámico
    hoy = datetime.datetime.now().strftime("%Y%m%d")
    filename_parts = [f"reporte_liquidaciones_{hoy}"]
    if uid is not None:
        filename_parts.append(f"u{uid}")
    if mes is not None:
        filename_parts.append(f"m{mes:02d}")
    if ano is not None:
        filename_parts.append(f"a{ano}")
    filename = "_".join(filename_parts) + ".pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # Documento
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Liquidaciones",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()

    # Estilos (igual que antes)
    title_style = ParagraphStyle('CustomTitle', parent=styles['Title'], fontSize=18, leading=22,
                                 textColor=colors.HexColor('#1A237E'), alignment=1, spaceAfter=12)
    subtitle_style = ParagraphStyle('Subtitle', parent=styles['Normal'], fontSize=10,
                                    textColor=colors.HexColor('#455A64'), alignment=1, spaceAfter=12)
    header_cell_style = ParagraphStyle('HeaderCell', parent=styles['Normal'], fontSize=10,
                                       textColor=colors.whitesmoke, alignment=1)
    cell_style_center = ParagraphStyle('CellCenter', parent=styles['Normal'], fontSize=9,
                                       alignment=1, leading=12, spaceAfter=2)
    cell_style_left = ParagraphStyle('CellLeft', parent=styles['Normal'], fontSize=9,
                                     alignment=0, leading=12, spaceAfter=2)

    elements = []
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Liquidaciones", title_style))

    filtro_txt = []
    if uid is not None:
        filtro_txt.append(f"Usuario: {uid}")
    if mes is not None:
        meses = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
                 "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
        filtro_txt.append(f"Mes: {meses[mes] if 1 <= mes <= 12 else mes}")
    if ano is not None:
        filtro_txt.append(f"Año: {ano}")

    subtitle = f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    if filtro_txt:
        subtitle = " • ".join(filtro_txt) + " • " + subtitle

    elements.append(Paragraph(subtitle, subtitle_style))
    elements.append(Spacer(1, 6))

    # Encabezados y data
    headers = [
        Paragraph("Año", header_cell_style),
        Paragraph("Mes", header_cell_style),
        Paragraph("Total Haberes", header_cell_style),
        Paragraph("Total Descuentos", header_cell_style),
        Paragraph("Sueldo Líquido", header_cell_style),
        Paragraph("Trabajador", header_cell_style),
    ]
    data = [headers]

    solicitudes = Liquidacion.objects.all().order_by('-fecha_emision')
    if ano is not None:
        solicitudes = solicitudes.filter(periodo_ano=ano)
    if mes is not None:
        solicitudes = solicitudes.filter(periodo_mes=mes)
    if uid is not None:
        # intenta por FK o por campo id
        solicitudes = solicitudes.filter(models.Q(trabajador_id=uid) | models.Q(trabajador__id=uid))

    # Helpers
    def fmt_mes(m):
        try:
            mi = int(m)
            meses = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
                     "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
            return meses[mi] if 1 <= mi <= 12 else str(m)
        except Exception:
            return str(m) if m is not None else ""

    def fmt_moneda(x):
        try:
            valor = float(x) if x is not None else 0.0
            entero = int(round(valor))
            return f"{entero:,}".replace(",", ".")
        except Exception:
            return str(x) if x is not None else ""

    if solicitudes.exists():
        for s in solicitudes:
            try:
                trabajador = getattr(s, 'trabajador', None)
                if trabajador:
                    trabajador_name = (trabajador.get_full_name() or trabajador.username or '').strip()
                else:
                    trabajador_name = str(getattr(s, 'trabajador_id', ''))
            except Exception:
                trabajador_name = str(getattr(s, 'trabajador_id', ''))

            fila = [
                Paragraph(str(s.periodo_ano), cell_style_center),
                Paragraph(fmt_mes(s.periodo_mes), cell_style_center),
                Paragraph(fmt_moneda(s.total_haberes), cell_style_center),
                Paragraph(fmt_moneda(s.total_descuentos), cell_style_center),
                Paragraph(fmt_moneda(s.sueldo_liquido), cell_style_center),
                Paragraph(trabajador_name, cell_style_left),
            ]
            data.append(fila)
    else:
        data.append([
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("-", cell_style_center),
            Paragraph("No hay liquidaciones registradas para los filtros seleccionados.", cell_style_left),
        ])

    col_widths = [2.2 * cm, 3.0 * cm, 3.8 * cm, 4.0 * cm, 4.2 * cm, 4.0 * cm]
    table = Table(data, colWidths=col_widths, repeatRows=1)

    # Zebra + estilo base (igual que antes)
    num_rows = len(data)
    zebra_styles = []
    for i in range(1, num_rows):
        bg_color = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg_color))

    base_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEBEFORE', (0, 0), (0, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LINEAFTER', (-1, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('ALIGN', (0, 1), (0, -1), 'CENTER'),
        ('ALIGN', (1, 1), (1, -1), 'CENTER'),
        ('ALIGN', (2, 1), (4, -1), 'CENTER'),
        ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#B0BEC5')),
    ])

    table.setStyle(TableStyle(zebra_styles + base_style.getCommands()))
    elements.append(table)

    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de registros: {solicitudes.count()}", styles['Normal']))

    def _header_footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc_.leftMargin, doc_.height + doc_.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.height + doc_.topMargin - 10,
                               "Reporte de Liquidaciones")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc_.leftMargin, doc_.bottomMargin - 10,
                          f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response

@login_required
def descargar_reporte_asistencia_pdf2_editable(request):
    """
    Descarga PDF de Asistencia con filtros GET:
      - usuario (id del trabajador)
      - mes (1..12)
      - ano (YYYY)
    """
    def _to_int(v, default=None):
        try:
            return int(v)
        except Exception:
            return default

    uid = _to_int(request.GET.get('usuario') or request.GET.get('user') or request.GET.get('trabajador'), default=None)
    month = _to_int(request.GET.get('mes'), default=None)
    year = _to_int(request.GET.get('ano'), default=None)

    # normaliza mes y año
    if month is not None and not (1 <= month <= 12):
        month = None

    now = datetime.datetime.now()
    if year is None:
        year = now.year

    # filename dinámico
    filename = f"reporte_asistencia_{year:04d}{(month or 0):02d}"
    if uid is not None:
        filename += f"_u{uid}"
    filename += ".pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # pdf doc
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Asistencia",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('CustomTitle', parent=styles['Title'], fontSize=18, leading=22,
                                 textColor=colors.HexColor('#1A237E'), alignment=1, spaceAfter=12)
    subtitle_style = ParagraphStyle('Subtitle', parent=styles['Normal'], fontSize=10,
                                    textColor=colors.HexColor('#455A64'), alignment=1, spaceAfter=12)
    header_cell_style = ParagraphStyle('HeaderCell', parent=styles['Normal'], fontSize=10,
                                       textColor=colors.whitesmoke, alignment=1)
    cell_center = ParagraphStyle('CellCenter', parent=styles['Normal'], fontSize=9, alignment=1, leading=12)
    cell_left = ParagraphStyle('CellLeft', parent=styles['Normal'], fontSize=9, alignment=0, leading=12)

    elements = []
    # filtro legible
    filtro = []
    if uid is not None:
        filtro.append(f"Usuario: {uid}")
    if month is not None:
        meses_n = ["", "Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre"]
        filtro.append(f"Mes: {meses_n[month] if 1 <= month <= 12 else month}")
    if year:
        filtro.append(f"Año: {year}")
    subtitle = " • ".join(filtro) + " • " if filtro else ""
    subtitle = subtitle + f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    elements.append(Paragraph("TiCaShop — Reporte Histórico de Asistencia", title_style))
    elements.append(Paragraph(subtitle, subtitle_style))
    elements.append(Spacer(1, 6))

    headers = [
        Paragraph("Fecha", header_cell_style),
        Paragraph("Hora Entrada", header_cell_style),
        Paragraph("Hora Salida", header_cell_style),
        Paragraph("Trabajador", header_cell_style),
    ]
    data = [headers]

    qs = Asistencia.objects.all().order_by('fecha')
    if year is not None:
        qs = qs.filter(fecha__year=year)
    if month is not None:
        qs = qs.filter(fecha__month=month)
    if uid is not None:
        qs = qs.filter(models.Q(trabajador_id=uid) | models.Q(trabajador__id=uid))

    def fmt_fecha(d):
        try:
            return d.strftime('%d/%m/%Y')
        except Exception:
            return str(d) if d else ''

    def fmt_hora(h):
        try:
            return h.strftime('%H:%M') if h else '—'
        except Exception:
            return str(h) if h else '—'

    if qs.exists():
        for s in qs:
            try:
                trabajador = s.trabajador
                trabajador_name = (getattr(trabajador, 'get_full_name', lambda: '')() or getattr(trabajador, 'username', None) or str(getattr(trabajador, 'id', s.trabajador_id)))
            except Exception:
                trabajador_name = str(getattr(s, 'trabajador_id', ''))
            row = [
                Paragraph(fmt_fecha(s.fecha), cell_center),
                Paragraph(fmt_hora(s.hora_entrada), cell_center),
                Paragraph(fmt_hora(s.hora_salida), cell_center),
                Paragraph(trabajador_name, cell_left),
            ]
            data.append(row)
    else:
        data.append([
            Paragraph("Sin registros para los filtros seleccionados", cell_center),
            Paragraph("—", cell_center),
            Paragraph("—", cell_center),
            Paragraph("—", cell_center),
        ])

    col_widths = [3.0 * cm, 3.2 * cm, 3.2 * cm, 8.0 * cm]
    table = Table(data, colWidths=col_widths, repeatRows=1)

    # zebra styles
    zebra = []
    for i in range(1, len(data)):
        bg = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra.append(('BACKGROUND', (0, i), (-1, i), bg))

    base_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ('ALIGN', (0,1), (2,-1), 'CENTER'),
        ('ALIGN', (3,1), (3,-1), 'LEFT'),
        ('LINEBELOW', (0,0), (-1,0), 0.5, colors.HexColor('#B0BEC5')),
    ])
    table.setStyle(TableStyle(zebra + base_style.getCommands()))
    elements.append(table)

    elements.append(Spacer(1,10))
    elements.append(Paragraph(f"Total de registros: {qs.count()}", styles['Normal']))

    def _header_footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc_.leftMargin, doc_.height + doc_.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.height + doc_.topMargin - 10,
                               "Reporte de Asistencia")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc_.leftMargin, doc_.bottomMargin - 10,
                          f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.bottomMargin - 10,
                               f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response

@login_required
def descargar_reporte_vacaciones_pdf_editable(request):
    """
    Descarga PDF de Vacaciones filtrable por GET:
      - usuario: id del usuario (Vacaciones.usuario)
      - mes: 1..12 (filtra por fecha_inicio__month) 
      - ano: YYYY (filtra por fecha_inicio__year)
    """
    def _to_int(v, default=None):
        try:
            return int(v)
        except Exception:
            return default

    uid = _to_int(request.GET.get('usuario') or request.GET.get('user') or request.GET.get('usuario_id'), default=None)
    mes = _to_int(request.GET.get('mes'), default=None)
    ano = _to_int(request.GET.get('ano'), default=None)

    # Normaliza mes
    if mes is not None and not (1 <= mes <= 12):
        mes = None

    now = datetime.datetime.now()
    if ano is None:
        ano = now.year

    # Nombre de archivo
    filename = f"reporte_vacaciones_{ano:04d}{(mes or 0):02d}"
    if uid is not None:
        filename += f"_u{uid}"
    filename += ".pdf"

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    # Documento PDF (mismos estilos que los otros reportes)
    doc = SimpleDocTemplate(
        response,
        pagesize=letter,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2.2 * cm,
        bottomMargin=2 * cm,
        title="TiCaShop - Reporte Histórico de Vacaciones",
        author="TiCaShop LATAM"
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('CustomTitle', parent=styles['Title'], fontSize=18, leading=22,
                                 textColor=colors.HexColor('#1A237E'), alignment=1, spaceAfter=12)
    subtitle_style = ParagraphStyle('Subtitle', parent=styles['Normal'], fontSize=10,
                                    textColor=colors.HexColor('#455A64'), alignment=1, spaceAfter=12)
    header_cell_style = ParagraphStyle('HeaderCell', parent=styles['Normal'], fontSize=10,
                                       textColor=colors.whitesmoke, alignment=1)
    cell_center = ParagraphStyle('CellCenter', parent=styles['Normal'], fontSize=9, alignment=1, leading=12)
    cell_left = ParagraphStyle('CellLeft', parent=styles['Normal'], fontSize=9, alignment=0, leading=12)

    elements = []
    # Título y subtítulo describiendo filtros
    filtro_txt = []
    if uid is not None:
        filtro_txt.append(f"Usuario: {uid}")
    if mes is not None:
        meses_n = ["", "Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre"]
        filtro_txt.append(f"Mes: {meses_n[mes] if 1 <= mes <= 12 else mes}")
    if ano is not None:
        filtro_txt.append(f"Año: {ano}")

    subtitle = f"Generado el {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}"
    if filtro_txt:
        subtitle = " • ".join(filtro_txt) + " • " + subtitle

    elements.append(Paragraph("TiCaShop — Reporte Histórico de Vacaciones", title_style))
    elements.append(Paragraph(subtitle, subtitle_style))
    elements.append(Spacer(1, 6))

    # Encabezados y construcción de datos
    headers = [
        Paragraph("Empleado", header_cell_style),
        Paragraph("Fecha Inicio", header_cell_style),
        Paragraph("Fecha Fin", header_cell_style),
        Paragraph("Días", header_cell_style),
        Paragraph("Estado", header_cell_style),
    ]
    data = [headers]

    qs = Vacaciones.objects.all().order_by('-fecha_inicio')
    if ano is not None:
        qs = qs.filter(fecha_inicio__year=ano)
    if mes is not None:
        qs = qs.filter(fecha_inicio__month=mes)
    if uid is not None:
        qs = qs.filter(models.Q(usuario_id=uid) | models.Q(usuario__id=uid))

    def fmt_fecha(dt):
        try:
            return dt.strftime('%d/%m/%Y')
        except Exception:
            return str(dt) if dt else ''

    for s in qs:
        empleado = (getattr(s.usuario, 'get_full_name', lambda: '')() or getattr(s.usuario, 'username', None) or str(getattr(s.usuario, 'id', s.usuario_id)))
        fila = [
            Paragraph(empleado, cell_left),
            Paragraph(fmt_fecha(s.fecha_inicio), cell_center),
            Paragraph(fmt_fecha(s.fecha_fin), cell_center),
            Paragraph(str(s.dias_solicitados), cell_center),
            Paragraph(str(s.estado), cell_center),
        ]
        data.append(fila)

    if len(data) == 1:
        data.append([
            Paragraph("Sin registros para los filtros seleccionados", cell_center),
            Paragraph("—", cell_center),
            Paragraph("—", cell_center),
            Paragraph("—", cell_center),
            Paragraph("—", cell_center),
        ])

    col_widths = [6.5*cm, 3.2*cm, 3.2*cm, 2.0*cm, 3.0*cm]
    table = Table(data, colWidths=col_widths, repeatRows=1)

    # Zebra + estilo base
    zebra_styles = []
    for i in range(1, len(data)):
        bg = colors.HexColor('#E8EAF6') if i % 2 == 0 else colors.HexColor('#F5F7FA')
        zebra_styles.append(('BACKGROUND', (0, i), (-1, i), bg))

    base_style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#3F51B5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 11),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#CFD8DC')),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ('ALIGN', (1,1), (2,-1), 'CENTER'),
        ('ALIGN', (3,1), (3,-1), 'CENTER'),
        ('ALIGN', (4,1), (4,-1), 'CENTER'),
        ('LINEBELOW', (0,0), (-1,0), 0.5, colors.HexColor('#B0BEC5')),
    ])
    table.setStyle(TableStyle(zebra_styles + base_style.getCommands()))
    elements.append(table)

    elements.append(Spacer(1, 10))
    elements.append(Paragraph(f"Total de registros: {qs.count()}", styles['Normal']))

    # Header/Footer
    def _header_footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor('#455A64'))
        canvas.drawString(doc_.leftMargin, doc_.height + doc_.topMargin - 10, "TiCaShop LATAM")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.height + doc_.topMargin - 10, "Reporte de Vacaciones")
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor('#607D8B'))
        canvas.drawString(doc_.leftMargin, doc_.bottomMargin - 10, f"Generado: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
        canvas.drawRightString(doc_.pagesize[0] - doc_.rightMargin, doc_.bottomMargin - 10, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return response