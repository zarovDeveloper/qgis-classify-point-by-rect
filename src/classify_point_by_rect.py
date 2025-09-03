import os

os.environ["PROJ_LIB"] = "/Applications/QGIS-LTR.app/Contents/Resources/proj"

import sys
import argparse
import random
from typing import Optional

from qgis.core import (
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsField,
    QgsProject,
    QgsRendererCategory,
    QgsSpatialIndex,
    QgsSymbol,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor


def load_layer(path: str, name: str) -> Optional[QgsVectorLayer]:
    """
    Загружает векторный слой из файла.

    Args:
        path: Путь к файлу слоя.
        name: Имя слоя.

    Returns:
        Объект QgsVectorLayer или None в случае ошибки.
    """
    if not os.path.exists(path):
        print(f"Ошибка: Файл не найден -> {path}", file=sys.stderr)
        return None

    layer = QgsVectorLayer(path, name, "ogr")
    if not layer.isValid():
        print(f"Ошибка: Не удалось загрузить слой -> {path}", file=sys.stderr)
        return None

    print(f"Слой '{name}' успешно загружен.")
    return layer


def create_spatial_index(layer: QgsVectorLayer) -> QgsSpatialIndex:
    """
    Создает и возвращает пространственный индекс для слоя.

    Args:
        layer: Векторный слой.

    Returns:
        Объект QgsSpatialIndex.
    """
    index = QgsSpatialIndex(layer.getFeatures())
    print(f"Пространственный индекс для слоя '{layer.name()}' создан.")
    return index


def map_points_to_rectangles(
    point_layer: QgsVectorLayer,
    rect_layer: QgsVectorLayer,
    rect_index: QgsSpatialIndex,
) -> dict[int, list[QgsFeature]]:
    """
    Сопоставляет точки с содержащими их прямоугольниками.

    Args:
        point_layer: Слой с точками.
        rect_layer: Слой с прямоугольниками.
        rect_index: Пространственный индекс прямоугольников.

    Returns:
        Словарь, где ключ - ID прямоугольника, значение - список точек.
    """
    point_map = {rect.id(): [] for rect in rect_layer.getFeatures()}

    for point_feat in point_layer.getFeatures():
        point_geom = point_feat.geometry()
        # Находим кандидатов для пересечения
        candidate_ids = rect_index.intersects(point_geom.boundingBox())

        for rect_id in candidate_ids:
            rect_feat = rect_layer.getFeature(rect_id)
            if rect_feat.geometry().contains(point_geom):
                point_map[rect_feat.id()].append(point_feat)
                break  # Точка может быть только в одном прямоугольнике

    total_points = sum(len(points) for points in point_map.values())
    print(f"Сопоставлено {total_points} точек с прямоугольниками.")
    return point_map


def classify_and_style_layer(
    point_layer: QgsVectorLayer,
    point_map: dict[int, list[QgsFeature]],
    rect_features: list[QgsFeature],
) -> bool:
    """
    Классифицирует точки по принадлежности к прямоугольникам и стилизует слой.

    Args:
        point_layer: Слой точек для обновления.
        point_map: Словарь сопоставления точек и прямоугольников.
        rect_features: Список всех объектов-прямоугольников.

    Returns:
        True в случае успеха, False в противном случае.
    """
    field_name = "rect_id"
    provider = point_layer.dataProvider()

    # 1. Добавить поле для ID класса, если его нет
    if provider.fieldNameIndex(field_name) == -1:
        print(f"Добавление поля '{field_name}' в слой '{point_layer.name()}'.")
        if not provider.addAttributes([QgsField(field_name, QVariant.Int)]):
            print(f"Ошибка: Не удалось добавить поле '{field_name}'.", file=sys.stderr)
            return False
        point_layer.updateFields()

    field_index = provider.fieldNameIndex(field_name)

    # 2. Заполнить поле ID прямоугольника для каждой точки
    point_layer.startEditing()
    try:
        updated_count = 0
        for rect_id, points in point_map.items():
            for point_feat in points:
                point_layer.changeAttributeValue(point_feat.id(), field_index, rect_id)
                updated_count += 1

        if not point_layer.commitChanges():
            print("Ошибка: Не удалось сохранить атрибуты.", file=sys.stderr)
            point_layer.rollBack()
            return False
        print(f"Атрибуты для {updated_count} точек успешно обновлены.")
    except Exception as e:
        print(f"Критическая ошибка при обновлении атрибутов: {e}", file=sys.stderr)
        point_layer.rollBack()
        return False

    # 3. Создать и применить категоризированный стиль
    categories = []
    rect_ids = [r.id() for r in rect_features if r.id() in point_map]

    for rect_id in sorted(rect_ids):
        color = QColor.fromRgb(
            random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)
        )
        symbol = QgsSymbol.defaultSymbol(point_layer.geometryType())
        symbol.setColor(color)

        category = QgsRendererCategory(rect_id, symbol, f"Rectangle {rect_id}")
        categories.append(category)

    renderer = QgsCategorizedSymbolRenderer(field_name, categories)
    point_layer.setRenderer(renderer)
    point_layer.triggerRepaint()

    # Сохраняем стиль как стиль по умолчанию в GeoPackage
    point_layer.saveStyleToDatabase(
        "default", "Стиль по категориям, созданный скриптом", True, ""
    )
    print("Стиль слоя сохранен в файл GeoPackage.")

    print(f"Слой '{point_layer.name()}' стилизован по категориям.")
    return True


def process_layers(points_path: str, rects_path: str) -> bool:
    """
    Выполняет основную логику обработки слоев.
    """
    point_layer = load_layer(points_path, "points")
    rect_layer = load_layer(rects_path, "rectangles")

    if point_layer is None or rect_layer is None:
        return False

    # Основная логика
    rect_features = list(rect_layer.getFeatures())
    rect_index = create_spatial_index(rect_layer)
    point_map = map_points_to_rectangles(point_layer, rect_layer, rect_index)

    success = classify_and_style_layer(point_layer, point_map, rect_features)

    # Чтобы увидеть результат в QGIS, слои не должны быть удалены.
    # Если скрипт будет падать, можно раскомментировать.
    # del point_layer
    # del rect_layer
    # print("Объекты слоев очищены.")

    return success


def main():
    """
    Главная функция для выполнения скрипта.
    """
    qgs = QgsApplication([], False)
    qgs.initQgis()

    try:
        parser = argparse.ArgumentParser(
            description="Классифицирует точки по их расположению в прямоугольниках и стилизует слой.",
            formatter_class=argparse.RawTextHelpFormatter,
            epilog="""
    Пример использования:
    python src/classify_point_by_rect.py --points data/points.gpkg --rects data/rectangles.gpkg
    """,
        )
        parser.add_argument(
            "--points", required=True, help="Путь к слою с точками (.gpkg)"
        )
        parser.add_argument(
            "--rects", required=True, help="Путь к слою с прямоугольниками (.gpkg)"
        )
        args = parser.parse_args()

        success = process_layers(args.points, args.rects)
        if success:
            print("\n=== Обработка завершена успешно! ===")
        else:
            print("\n=== Обработка завершена с ошибками! ===")
            sys.exit(1)

    finally:
        qgs.exitQgis()


if __name__ == "__main__":
    main()
