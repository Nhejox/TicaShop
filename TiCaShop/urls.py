from django.contrib import admin
from django.urls import path

# Importación COMPLETA de todas las funciones de vista que usas desde rrhh.views.
# Nota: profile_view debe ser importada directamente junto con las demás.
from rrhh.views import (
    home, user_logout, ver_asistencia, vacaciones, liquidacion, administracionRrhh, admin_rrhh,
    reportesRrhh, marcar_entrada, marcar_salida, ver_asistencia_usuario, 
    login_page, verify_mfa, disable_mfa, administracion_vacaciones, 
    aprobar_solicitud, rechazar_solicitud, asistenciaRrhh, liquidacionRrhh, profile_view,
    generacion_liquidacion_rrhh, ver_liquidacion_detalle, generar_liquidacion_pdf, firmar_liquidacion, perfil_usuario,
    crear_sugerencia, descargar_reporte_vacaciones, descargar_reporte_vacaciones_pdf, descargar_mis_vacaciones_pdf,
    grafico_asistencia, descargar_reporte_asistencia_pdf, descargar_reporte_liquidaciones_pdf, descargar_reporte_vacaciones_pdf,
    descargar_reporte_asistencia_pdf2, descargar_reporte_liquidaciones_pdf2, descargar_reporte_vacaciones_pdf3,
    descargar_reporte_liquidaciones_pdf2_editable, descargar_reporte_asistencia_pdf2_editable, descargar_reporte_vacaciones_pdf_editable
    
)


urlpatterns = [
    # Rutas de Administración de Django
    path('admin/', admin.site.urls),
    
    # Rutas de Autenticación y Perfil
    path('', home, name='home'),
    path('login/', login_page, name='login'),
    path('logout/', user_logout, name='logout'),
    path('profile/', profile_view, name='profile'), 
    path('verify_mfa/', verify_mfa, name='verify_mfa'),
    path('disable_mfa/', disable_mfa, name='disable_mfa'),
    path('admin_site/', admin_rrhh, name='admin_rhh'),  
    
    # Rutas de Sugerencias
    path('sugerencias/', crear_sugerencia, name='sugerencias'),

    # Rutas de Asistencia (Trabajador)
    path('asistencia/', ver_asistencia, name='asistencia'),
    path('marcar_entrada/', marcar_entrada, name='marcar_entrada'),
    path('marcar_salida/', marcar_salida, name='marcar_salida'),

    # Rutas de Empleado (Liquidación y Vacaciones)
    path('vacaciones/', vacaciones, name='vacaciones'),
    path('liquidacion/', liquidacion, name='liquidacion'),

    # Rutas de Administración General (RRHH Dashboard y Reportes)
    path('administracionRrhh/', administracionRrhh, name='administracionRrhh'),
    path('reportesRrhh/', reportesRrhh, name='reportesRrhh'),
    
    # Rutas de RRHH (Vistas de solo lectura)
    path('admin_rrhh/asistencia/', asistenciaRrhh, name='asistencia_rrhh'),
    path('admin_rrhh/liquidacion/', liquidacionRrhh, name='liquidacion_rrhh'),
    path('admin_rrhh/ver_asistencia/<int:user_id>/', ver_asistencia_usuario, name='ver_asistencia_usuario'),
    
    # RUTAS DE GESTIÓN DE VACACIONES (NUEVAS)
    path('admin_rrhh/vacaciones/', administracion_vacaciones, name='administracion_vacaciones'),
    path('admin_rrhh/vacaciones/aprobar/<int:pk>/', aprobar_solicitud, name='aprobar_solicitud'),
    path('admin_rrhh/vacaciones/rechazar/<int:pk>/', rechazar_solicitud, name='rechazar_solicitud'),

    # Rutas de Liquidación (RRHH)
    path('liquidacion/', liquidacion, name='liquidacion'),
    path('rrhh/liquidaciones/generar/', generacion_liquidacion_rrhh, name='generacion_liquidacion_rrhh'),
    path('rrhh/liquidaciones/<int:liquidacion_id>/', ver_liquidacion_detalle, name='ver_liquidacion_detalle'),
    path('administracionRrhh/', administracionRrhh, name='administracionRrhh'),
    path('reportesRrhh/', reportesRrhh, name='reportesRrhh'),
    path('liquidacion/generar/', generacion_liquidacion_rrhh, name='generacion_liquidacion_rrhh'),
    path('liquidacion/<int:liquidacion_id>/pdf/', generar_liquidacion_pdf, name='generar_liquidacion_pdf'),
    path('liquidacion/<int:liquidacion_id>/firmar/', firmar_liquidacion, name='firmar_liquidacion'),
    path('perfil/', perfil_usuario, name='perfil_usuario'),

    #Descarga de pdf 
    path('admin_rrhh/reporte/vacaciones/', descargar_reporte_vacaciones, name='descargar_reporte_vacaciones'),
    #path('admin_rrhh/reporte/vacaciones/pdf/', descargar_reporte_vacaciones_pdf, name='descargar_reporte_vacaciones_pdf'),
    #path('admin_rrhh/reporte/asistencia/pdf/', descargar_reporte_asistencia_pdf, name='descargar_reporte_asistencia_pdf'),
    #path('admin_rrhh/reporte/liquidaciones/pdf/', descargar_reporte_liquidaciones_pdf, name='descargar_reporte_liquidaciones_pdf'),

    path('admin_rrhh/reporte/asistencia/pdf/', descargar_reporte_asistencia_pdf2, name='descargar_reporte_asistencia_pdf2'),
    path('admin_rrhh/reporte/liquidaciones/pdf/', descargar_reporte_liquidaciones_pdf2, name='descargar_reporte_liquidaciones_pdf2'),
    path('admin_rrhh/reporte/vacaciones/pdf/', descargar_reporte_vacaciones_pdf3, name='descargar_reporte_vacaciones_pdf3'),

    #descargas pdf editables
    path("rrhh/liquidaciones/pdf/editable/",descargar_reporte_liquidaciones_pdf2_editable, name="descargar_reporte_liquidaciones_pdf2_editable"),
    path('admin_rrhh/reporte/asistencia/pdf/editable/', descargar_reporte_asistencia_pdf2_editable, name='descargar_reporte_asistencia_pdf2_editable'),
    path('admin_rrhh/reporte/vacaciones/pdf/editable/', descargar_reporte_vacaciones_pdf_editable, name='descargar_reporte_vacaciones_pdf_editable'),
    #path("rrhh/asistencia/pdf/<int:user_id>/<int:mes>/<int:anio>/",descargar_reporte_asistencia_pdf_editable, name="descargar_reporte_asistencia_pdf_editable"),


    #Descarga de pdf trabajador
    path('mis-vacaciones/pdf/', descargar_mis_vacaciones_pdf, name='descargar_mis_vacaciones_pdf'),
    
    
    # Rutas de Gráficos y Reportes
    path("rrhh/grafico-asistencia/<int:mes>/<int:ano>/", grafico_asistencia, name="grafico_asistencia"),
    path('rrhh/reportes/', reportesRrhh, name='reportesRrhh'),

]