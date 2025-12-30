from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import CustomUser, Asistencia, Vacaciones # Importamos Vacaciones
from django.utils import timezone #agregados
from django.contrib import messages #agregados



# Para extender la funcionalidad del admin de usuarios
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'first_name', 'last_name','cargo', 'departamento','area', 'is_staff', 'mfa_enable', 'rut')

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        
        if 'date_joined' in readonly:
            readonly.remove('date_joined')
        return readonly

   
    fieldsets = UserAdmin.fieldsets + (
        ('MFA Status', {'fields': ('mfa_secret', 'mfa_enable')}),
        # Agregue campos para poder editarlos -Dato Empleado-
        ('Datos Empleado', {'fields': ('area', 'cargo', 'departamento', 'fono', 'rut', 'sueldo_base', 'fecha_ingreso_rrhh', 'afp', 'plan_salud_monto', 'esta_afiliado_seguro_cesantia')}),
    )

admin.site.register(CustomUser, CustomUserAdmin)
admin.site.register(Asistencia)

#--------------------------------------Nuevo---------------------------------------
# ---------------------------------------------------------------------------------        

class VacacionesAdmin(admin.ModelAdmin):
    # Campos a mostrar en la lista de solicitudes
    list_display = (
        'usuario', 
        'fecha_inicio', 
        'fecha_fin', 
        'dias_solicitados', 
        'estado', 
        'fecha_solicitud', 
        'fecha_aprobacion'
    )
    
    # Filtros laterales para RRHH
    list_filter = ('estado', 'fecha_solicitud', 'usuario__departamento')
    
    # Búsqueda por empleado y comentarios
    search_fields = ('usuario__username', 'usuario__rut', 'comentario')
    
    # Los datos de la solicitud son de solo lectura, excepto los campos de Aprobación
    readonly_fields = ('usuario', 'fecha_solicitud', 'dias_solicitados', 'fecha_inicio', 'fecha_fin', 'comentario')

    # Acciones masivas para aprobar/rechazar
    actions = ['aprobar_vacaciones', 'rechazar_vacaciones']
    
    # Organización de campos en el formulario de detalle
    fieldsets = (
        ('Información de la Solicitud', {
            'fields': ('usuario', 'fecha_inicio', 'fecha_fin', 'dias_solicitados', 'comentario', 'fecha_solicitud')
        }),
        ('Gestión RRHH', {
            'fields': ('estado', 'fecha_aprobacion', 'razon_rechazo'),
        }),
    )

    # Lógica de acción para aprobar solicitudes seleccionadas
    @admin.action(description="Aprobar solicitudes seleccionadas")
    def aprobar_vacaciones(self, request, queryset):
        # Solo procesa solicitudes pendientes
        solicitudes_pendientes = queryset.filter(estado='PENDIENTE')
        
        actualizado = solicitudes_pendientes.update(
            estado='APROBADA', 
            fecha_aprobacion=timezone.now().date() # Se establece la fecha de aprobación
        )
        
        if actualizado > 0:
            self.message_user(
                request, 
                f'{actualizado} solicitudes de vacaciones han sido aprobadas, y se ha registrado la fecha de aprobación.', 
                level=messages.SUCCESS
            )
        else:
             self.message_user(
                request, 
                'Ninguna de las solicitudes seleccionadas estaba PENDIENTE.', 
                level=messages.WARNING
            )
    
    # Lógica de acción para rechazar solicitudes seleccionadas
    @admin.action(description="Rechazar solicitudes seleccionadas")
    def rechazar_vacaciones(self, request, queryset):
        solicitudes_pendientes = queryset.filter(estado='PENDIENTE')

        actualizado = solicitudes_pendientes.update(
            estado='RECHAZADA',
            fecha_aprobacion=None # Se elimina la fecha de aprobación al rechazar
        )
        
        if actualizado > 0:
            self.message_user(
                request, 
                f'{actualizado} solicitudes de vacaciones han sido rechazadas.', 
                level=messages.ERROR
            )
        else:
             self.message_user(
                request, 
                'Ninguna de las solicitudes seleccionadas estaba PENDIENTE.', 
                level=messages.WARNING
            )

    # Sobreescribir save_model para manejar la fecha de aprobación si se aprueba manualmente desde el detalle
    def save_model(self, request, obj, form, change):
        # Si se marca como APROBADA y no tiene fecha, la asignamos automáticamente
        if obj.estado == 'APROBADA' and not obj.fecha_aprobacion:
            obj.fecha_aprobacion = timezone.now().date()
        # Si se cambia a otro estado, limpiamos la fecha de aprobación
        elif obj.estado != 'APROBADA':
            obj.fecha_aprobacion = None
            
        super().save_model(request, obj, form, change)

# REGISTRO EXPLÍCITO ELIMINADO: La traza del error indica que esta línea estaba causando la doble registración.
# admin.site.register(Vacaciones, VacacionesAdmin)
