import click
import math

from aeries_utils import AeriesData, AeriesCategory

from dataclasses import dataclass
from typing import Optional


@dataclass
class BoundaryResult:
    student_name: str
    current_overall: float

    target: float
    required_score: float
    percent_of_points: float


@dataclass
class PointsNeededResult:
    student_name: str
    current_overall: float

    target: float
    required_points: Optional[float]


def run_final_grade_calculations(
    periods: list[int],
    cookies: dict[str, str],
    use_boundary_rounding: bool,
    remaining_performance_points: float,
    boundaries_mode: bool = True,
) -> None:
    """
    Runs the selected final grade calculation.

    BOUNDARIES MODE:
        Calculates how many of the remaining performance points students
        need to reach or maintain grade boundaries.

    POINTS NEEDED MODE:
        Calculates how many additional performance points students need
        to reach their next upper grade boundary, accounting for the
        remaining points increasing the category denominator.

    :param periods: The list of period numbers to import grades.
    :param cookies: The cookies to use for Aeries authentication.
    :param use_boundary_rounding: Whether to account for grade rounding.
    :param remaining_performance_points: How many performance points remain.
    :param boundaries_mode: Whether to use the original boundary calculation.
    """
    if remaining_performance_points < 0:
        raise ValueError("remaining_performance_points cannot be negative.")

    aeries_data = AeriesData(periods=periods, cookies=cookies)
    aeries_data.extract_gradebook_ids_from_html()
    aeries_data.extract_student_ids_to_student_nums_from_html()
    aeries_data.extract_gradebook_information_from_html()
    aeries_data.fetch_aeries_detailed_overall_grades()

    if boundaries_mode:
        if remaining_performance_points <= 0:
            raise ValueError(
                "Boundaries mode requires remaining_performance_points > 0."
            )

        log_boundaries(
            periods,
            aeries_data,
            remaining_performance_points,
            use_boundary_rounding,
        )
    else:
        log_points_needed(
            periods,
            aeries_data,
            remaining_performance_points,
            use_boundary_rounding,
        )


def log_boundaries(
    periods,
    aeries_data: AeriesData,
    performance_points: float,
    use_boundary_rounding: bool,
) -> None:
    for period in periods:
        categories = aeries_data.periods_to_gradebook_information[period].categories

        click.echo(f"\n{'=' * 80}")
        click.echo(f"PERIOD: {period}")
        click.echo(f"{'=' * 80}")

        period_results = []

        student_names_to_overall_grades = (
            aeries_data.periods_to_student_names_to_detailed_overall_grades[period]
        )

        for student_name, overall_grade in student_names_to_overall_grades.items():
            results = _calculate_boundary_for_one_student(
                student_name,
                overall_grade,
                performance_points,
                categories,
                use_boundary_rounding=use_boundary_rounding,
            )

            if not results:
                continue

            period_results.append(results)

        def risk_sort(boundary_results: list[BoundaryResult]):
            possible_results = [
                result
                for result in boundary_results
                if 0 <= result.required_score <= performance_points
            ]

            if not possible_results:
                return float("inf")

            return -max(
                possible_results,
                key=lambda result: result.required_score,
            ).required_score

        for results in sorted(
            period_results,
            key=lambda r: (risk_sort(r), r[0].student_name),
        ):
            click.echo(
                f"\n{results[0].student_name} "
                f"({results[0].current_overall:.2f}%)"
            )

            for r in results:
                if r.target < r.current_overall:
                    label = "Keep"
                else:
                    label = "Reach"

                if r.required_score < 0:
                    click.echo(f"  {label} {r.target}%: Already secured")

                elif r.required_score > performance_points:
                    click.echo(f"  {label} {r.target}%: impossible to reach")

                else:
                    click.echo(
                        f"  {label} {r.target}%: "
                        f"{r.required_score:.2f}/{performance_points} "
                        f"({r.percent_of_points:.2f}%)"
                    )


def log_points_needed(
    periods,
    aeries_data: AeriesData,
    remaining_performance_points: float,
    use_boundary_rounding: bool,
) -> None:
    for period in periods:
        categories = aeries_data.periods_to_gradebook_information[period].categories

        click.echo(f"\n{'=' * 80}")
        click.echo(f"PERIOD: {period}")
        click.echo(f"{'=' * 80}")

        results = []

        student_names_to_overall_grades = (
            aeries_data.periods_to_student_names_to_detailed_overall_grades[period]
        )

        for student_name, overall_grade in student_names_to_overall_grades.items():
            current_overall = overall_grade["Total"]["category_percent"]

            target = get_next_upper_target(
                current_overall,
                use_boundary_rounding,
            )

            if target is None:
                continue

            required_points = _calculate_points_needed(
                overall_grade,
                categories,
                target,
                remaining_performance_points,
            )

            results.append(
                PointsNeededResult(
                    student_name=student_name,
                    current_overall=current_overall,
                    target=target,
                    required_points=required_points,
                )
            )

        for result in sorted(
            results,
            key=lambda r: (
                float("inf")
                if r.required_points is None
                else r.required_points,
                r.student_name,
            ),
        ):
            click.echo(
                f"\n{result.student_name} "
                f"({result.current_overall:.2f}%)"
            )

            if result.required_points is None:
                click.echo(
                    f"  Reach {result.target}%: "
                    "Impossible with perfect scores"
                )

            elif result.required_points <= 0:
                click.echo(
                    f"  Reach {result.target}%: Already secured"
                )

            else:
                click.echo(
                    f"  Reach {result.target}%: "
                    f"{result.required_points:.2f} points needed"
                )


def get_next_upper_target(
    current_overall: float,
    use_boundary_rounding: bool,
) -> Optional[float]:
    """
    Returns the next upper grade boundary for a student.
    """
    if current_overall < 60:
        return 59.5 if use_boundary_rounding else 60

    if current_overall >= 90:
        return None

    target = math.ceil(current_overall / 10) * 10

    if use_boundary_rounding:
        target -= 0.5

    return target


def _calculate_points_needed(
    overall_grade: dict[str, dict[str, float]],
    categories: dict[str, AeriesCategory],
    target_overall: float,
    remaining_performance_points: float,
) -> Optional[float]:
    """
    Calculates how many performance points a student needs
    to reach a target overall grade.

    Accounts for the remaining performance points increasing the
    category denominator.

    Returns None if the target cannot be reached, even with perfect scores.
    """
    current_overall = overall_grade["Total"]["category_percent"]

    performance_category_name = next(
        (
            name
            for name in overall_grade
            if name != "Total" and "Performance" in name
        ),
        None,
    )

    if performance_category_name is None:
        return None

    performance_category = overall_grade[performance_category_name]

    earned = float(performance_category["category_earned"])
    total = float(performance_category["category_total"])

    if total <= 0:
        return None

    performance_weight = categories[performance_category_name].weight

    current_performance_percent = earned / total * 100

    other_categories_contribution = (
        current_overall
        - performance_weight * current_performance_percent
    )

    target_performance_percent = (
        target_overall - other_categories_contribution
    ) / performance_weight

    # Already at or above the target.
    if current_overall >= target_overall:
        return 0

    # Cannot reach the target, even with infinitely many perfect points.
    if target_performance_percent >= 100:
        return None

    # Calculate total earned points needed against the future denominator.
    required_total_points = (
        target_performance_percent / 100
    ) * (total + remaining_performance_points)

    # Subtract points already earned to get points needed.
    points_needed = required_total_points - earned

    return max(0, points_needed)


def _calculate_boundary_for_one_student(
    student_name: str,
    overall_grade: dict[str, dict[str, float]],
    performance_points: float,
    categories: dict[str, AeriesCategory],
    use_boundary_rounding: bool,
) -> list[BoundaryResult]:
    current_overall = overall_grade["Total"]["category_percent"]

    performance_category_name = next(
        (
            name
            for name in overall_grade
            if name != "Total" and "Performance" in name
        ),
        None,
    )

    if performance_category_name is None:
        return []

    performance_category = overall_grade[performance_category_name]

    earned = float(performance_category["category_earned"])
    total = float(performance_category["category_total"])

    if total <= 0:
        return []

    performance_weight = categories[performance_category_name].weight

    current_performance_percent = earned / total * 100

    other_categories_contribution = (
        current_overall
        - performance_weight * current_performance_percent
    )

    def required_score(target_overall: float) -> float:
        required_performance_percent = (
            target_overall - other_categories_contribution
        ) / performance_weight

        required_earned = (
            required_performance_percent / 100
        ) * (total + performance_points)

        return required_earned - earned

    results: list[BoundaryResult] = []

    def add_result(target: float):
        score_needed = required_score(target)
        percent = score_needed / performance_points * 100

        results.append(
            BoundaryResult(
                student_name=student_name,
                current_overall=current_overall,
                target=target,
                required_score=score_needed,
                percent_of_points=percent,
            )
        )

    # Determine boundaries.
    if current_overall < 60:
        upper_target = 59.5 if use_boundary_rounding else 60
        lower_target = None

    elif current_overall < 90:
        lower_target = math.floor(current_overall / 10) * 10
        upper_target = math.ceil(current_overall / 10) * 10

        if lower_target == upper_target:
            upper_target += 10

        if use_boundary_rounding:
            lower_target -= 0.5
            upper_target -= 0.5

    else:
        lower_target = 89.5 if use_boundary_rounding else 90
        upper_target = None

    if lower_target is not None:
        add_result(lower_target)

    if upper_target is not None:
        add_result(upper_target)

    return results
