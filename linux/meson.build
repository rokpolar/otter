project('myapp', version: '1.0.0')

python = import('python').find_installation('python3')
python.install_sources(
  ['myapp/__init__.py', 'myapp/__main__.py', 'myapp/app.py'],
  pure: true, subdir: 'myapp',
)
python.install_sources(
  ['myapp/features/__init__.py', 'myapp/features/sidecar.py'],
  pure: true, subdir: 'myapp/features',
)

conf = configuration_data()
conf.set('PYTHON', python.full_path())
configure_file(
  input: 'myapp/myapp.in',
  output: 'myapp',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

install_data('data/myapp.desktop', install_dir: get_option('datadir') / 'applications')


# Shared Windows/Ubuntu USB host; macOS continues to use its native package.
python.install_sources(
  [
    '../sidecar_host/myapp_sidecar/__init__.py',
    '../sidecar_host/myapp_sidecar/model.py',
    '../sidecar_host/myapp_sidecar/protocol.py',
    '../sidecar_host/myapp_sidecar/h264.py',
    '../sidecar_host/myapp_sidecar/adb.py',
    '../sidecar_host/myapp_sidecar/session.py',
    '../sidecar_host/myapp_sidecar/streaming.py',
    '../sidecar_host/myapp_sidecar/linux.py',
    '../sidecar_host/myapp_sidecar/dbus.py',
    '../sidecar_host/myapp_sidecar/capture.py',
    '../sidecar_host/myapp_sidecar/gnome.py',
    '../sidecar_host/myapp_sidecar/x11.py',
    '../sidecar_host/myapp_sidecar/windows.py',
    '../sidecar_host/myapp_sidecar/win32.py',
    '../sidecar_host/myapp_sidecar/ffmpeg.py',
    '../sidecar_host/myapp_sidecar/cli.py',
  ],
  pure: true,
  subdir: 'myapp_sidecar',
)
install_data('../docs/SIDECAR-HOSTS.md', install_dir: get_option('datadir') / 'doc' / 'myapp')
