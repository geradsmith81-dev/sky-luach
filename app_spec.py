"""Sky Luach's settings for sharedcore (the app's identity stays in the app's own modules)."""
from sharedcore.appspec import AppSpec

SPEC = AppSpec(
    app='Sky Luach', slug='skyluach', prefix='SKYLUACH', port=8505,
    install_folder='SkyLuachApp', data_folder='SkyLuach',
    icon=r'assets\luach_icon.ico', shortcut='Sky Luach.lnk',
    data_dirs={'SKYLUACH_EPHEM_CACHE': ('cache', 'ephem')},
    clear_title='downloaded copy of the astronomy file',
    clear_text=('Sky Luach keeps nothing about you on this computer. The only thing it may store here is a downloaded '
                'copy of the NASA JPL astronomy file (de440s.bsp, about 33 MB), and only if the copy in the program '
                'folder is missing. Deleting it is safe: it is downloaded again when needed.'),
)
