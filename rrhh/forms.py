from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth import get_user_model
CustomUser = get_user_model()

class UserRegisterForm(UserCreationForm):
    username = forms.CharField(label='Nombre de Usuario')
    email = forms.EmailField()
    password1 = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput,
        help_text=''  # Oculta el texto de ayuda
    )
    password2 = forms.CharField(
        label='Confirme Contraseña',
        widget=forms.PasswordInput,
        help_text=''  
    )
 
    class Meta:
        model = CustomUser
        fields = ['username', 'email', 'password1', 'password2']
        labels = {
            'username' : 'Nombre de Usuario'
        }

class FirmaForm(forms.ModelForm):
    class Meta:
        model = CustomUser

        # Solo incluye el campo de firma
        fields = ('firma_digital',)

        widgets = {
            'firma_digital': forms.FileInput(attrs={
                # Usamos la clase de Bootstrap para archivos
                'class': 'form-control-file' 
            })
        }