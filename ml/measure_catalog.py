"""Interventions: category and evidence requirements, not fault diagnoses."""
CATALOG = {
 'R01':('led_upgrade','Модернизация освещения LED','investment',['electricity'],'lighting'),
 'R02':('night_power_policy','Режим сна ИТ-оборудования','operational',['electricity'],'it'),
 'R03':('off_hours_audit','Проверка потребления вне рабочего времени','diagnostic',['electricity'],'electricity'),
 'R04':('weather_automation','Погодозависимая автоматика отопления','investment',['heat','gas'],'automation'),
 'R05':('temperature_audit','Проверка температурного режима','diagnostic',['heat','gas'],'heating'),
 'R06':('envelope_improvement','Улучшение теплозащиты','investment',['heat','gas','electricity'],'envelope'),
 'R07':('window_replacement','Замена окон','investment',['heat','gas','electricity'],'windows'),
 'R08':('thermal_curtain','Установка тепловой завесы','investment',['heat','gas','electricity'],'entrance'),
 'R09':('water_leak_inspection','Проверка возможной утечки воды','diagnostic',['cold_water','hot_water'],'water'),
 'R10':('water_saving_fixtures','Водосберегающая арматура','investment',['cold_water','hot_water'],'fixtures'),
 'R11':('hvac_maintenance','Проверка климатического оборудования','diagnostic',['electricity'],'hvac'),
 'R12':('boiler_inspection','Проверка эффективности котельного оборудования','diagnostic',['gas'],'boiler'),
}
