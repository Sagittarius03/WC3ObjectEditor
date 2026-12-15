"""Labels for the icon studio. Language choice is independent of the map locale."""

LANGUAGES = ("Русский", "English", "Español", "Tiếng Việt", "简体中文")
LABELS = """Загрузка и создание иконок|Import and create icons|Importar y crear iconos|Nhập và tạo biểu tượng|导入和创建图标
Файлы…|Files…|Archivos…|Tệp…|文件…
Папка…|Folder…|Carpeta…|Thư mục…|文件夹…
Своя рамка…|Custom frame…|Marco personalizado…|Khung tùy chỉnh…|自定义边框…
Сброс рамки|Reset frame|Restablecer marco|Đặt lại khung|重置边框
Перетащите файлы или папку. К объекту будет привязана первая иконка.|Drop files or a folder. The first icon is assigned to the object.|Suelta archivos o una carpeta. El primer icono se asigna al objeto.|Thả tệp hoặc thư mục. Biểu tượng đầu tiên được gán cho đối tượng.|拖入文件或文件夹。首个图标将分配给该对象。
Перетащите изображение|Drag the image|Arrastra la imagen|Kéo hình ảnh|拖动图像
Имя|Name|Nombre|Tên|名称
Стиль и формат|Style and format|Estilo y formato|Kiểu và định dạng|样式和格式
Рамки|Frames|Marcos|Khung|边框
Размер|Size|Tamaño|Kích thước|尺寸
Свой|Custom|Personalizado|Tùy chỉnh|自定义
Оригинал|Original|Original|Gốc|原始大小
Заполнить|Fill|Rellenar|Lấp đầy|填充
Вписать|Fit|Ajustar|Vừa khung|适应
Масштаб, %|Zoom, %|Escala, %|Thu phóng, %|缩放, %
По центру|Center|Centrar|Căn giữa|居中
Выравнивание|Align|Alinear|Căn chỉnh|对齐
Качество BLP|BLP quality|Calidad BLP|Chất lượng BLP|BLP 质量
Обрезать, px|Crop, px|Recortar, px|Cắt, px|裁剪, px
Альфа|Alpha|Alfa|Alpha|透明通道
Чёрный край|Black border|Borde negro|Viền đen|黑边
Свечение|Glow|Brillo|Phát sáng|发光
Готовый BTN.blp без изменений|Keep original BTN.blp|Conservar BTN.blp|Giữ BTN.blp gốc|保留原始 BTN.blp
Добавить в карту и выбрать|Import and select|Importar y seleccionar|Nhập và chọn|导入并选择
Экспорт…|Export…|Exportar…|Xuất…|导出…
Отмена|Cancel|Cancelar|Hủy|取消
Файлов|Files|Archivos|Tệp|文件数
Изображения|Images|Imágenes|Hình ảnh|图像
Папка изображений|Image folder|Carpeta de imágenes|Thư mục ảnh|图像文件夹
Рамка с прозрачностью|Transparent frame|Marco transparente|Khung trong suốt|透明边框
Поддерживаемых изображений нет|No supported images|No hay imágenes compatibles|Không có ảnh được hỗ trợ|没有支持的图像
Выберите рамку|Choose a frame|Elige un marco|Chọn khung|选择边框
Выберите изображения|Select images|Elige imágenes|Chọn hình ảnh|选择图像
Повторное имя|Duplicate name|Nombre duplicado|Trùng tên|名称重复
Папка экспорта|Output folder|Carpeta de destino|Thư mục xuất|输出文件夹
Экспорт завершён|Export complete|Exportación completada|Đã xuất xong|导出完成
Экспорт|Export|Exportar|Xuất|导出
Заменить иконку?|Replace icon?|¿Reemplazar icono?|Thay biểu tượng?|替换图标？
Импорт иконок|Import icons|Importar iconos|Nhập biểu tượng|导入图标
Стиль|Style|Estilo|Kiểu|样式
Формат|Format|Formato|Định dạng|格式"""
TRANSLATIONS = {line.split("|")[0]: line.split("|") for line in LABELS.splitlines()}
