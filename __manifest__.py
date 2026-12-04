{
    'name': 'Attendance Geofence',
    'version': '1.0',
    'category': 'Human Resources',
    'depends': ['hr_attendance'],
'data': [
    'security/ir.model.access.csv',
    'views/res_company_views.xml',
    'views/mobile_page.xml',
],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}