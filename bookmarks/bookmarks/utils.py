from datetime import datetime, timedelta
from calendar import month_abbr
import re
from urllib.parse import parse_qsl, urlencode, urlsplit
from django.db.models import Count
from django.db.models.functions import TruncDate


DEFAULT_PORTS = {'http': 80, 'https': 443}

# Query parameters that only track where a click came from. They never change
# which page a URL points at.
TRACKING_PARAMS = {
    'fbclid', 'gclid', 'dclid', 'msclkid', 'igshid',
    'mc_cid', 'mc_eid', '_hsenc', '_hsmi',
}

_PERCENT_ESCAPE = re.compile(r'%[0-9a-fA-F]{2}')


def _is_tracking_param(name):
    name = name.lower()
    return name.startswith('utm_') or name in TRACKING_PARAMS


def normalize_url(url):
    """
    Return a key that is the same for URLs that point at the same page.

    The key is for comparing URLs, not for following: it has no scheme.
    For http and https URLs it ignores:

    - the scheme, so http and https are the same page
    - the case of the host, a trailing "." on it and the default port
    - a username and password in the URL
    - a trailing "/" on the path
    - the case of percent escapes ("%7e" and "%7E")
    - tracking query parameters (utm_* and the TRACKING_PARAMS names)
    - the order of the query parameters
    - the fragment, unless it is a route ("#!..." or "#/..."), as used by
      some single page sites

    The host is otherwise kept as it is: "www.example.com" and "example.com"
    can be different sites. The path keeps its case, because servers treat it
    as case sensitive.
    Any other URL, or one that cannot be parsed, is returned stripped of
    surrounding whitespace and otherwise unchanged. This never raises.
    """
    url = (url or '').strip()
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        host = parts.hostname
        port = parts.port
    except ValueError:
        return url
    if scheme not in DEFAULT_PORTS or not host:
        return url

    host = host.rstrip('.')
    if ':' in host:
        host = '[{}]'.format(host)  # IPv6
    if port and port != DEFAULT_PORTS[scheme]:
        host = '{}:{}'.format(host, port)

    path = _PERCENT_ESCAPE.sub(lambda m: m.group(0).upper(), parts.path)
    key = host + path.rstrip('/')

    query = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(name)
    )
    if query:
        key += '?' + urlencode(query)

    if parts.fragment.startswith(('!', '/')):
        key += '#' + parts.fragment
    return key


def build_activity_chart(queryset, start_date, activity_dict=None):
    """
    Build activity chart data structure for exactly one year of data.

    Args:
        queryset: Django queryset to aggregate (e.g., Bookmark.objects.filter(...))
        start_date: datetime.date object for chart start (typically Jan 1)
        activity_dict: optional pre-computed {date_str: count} dict; if provided,
                       no database query is issued (used when the caller has already
                       fetched all activity data in a single query).

    Returns:
        Dict with 'weeks' (list of weeks, each containing day dicts)
        and 'month_labels' (list of month label dicts with offset positions).
    """
    # Calculate end date as exactly 1 year from start
    end_date = start_date + timedelta(days=365)

    if activity_dict is None:
        # Query database for bookmark counts by date
        activity_data = queryset.filter(
            date_added__date__gte=start_date,
            date_added__date__lte=end_date
        ).annotate(
            date=TruncDate('date_added')
        ).values('date').annotate(
            count=Count('id')
        ).order_by('date')

        # Convert to dict for O(1) lookup
        activity_dict = {str(item['date']): item['count'] for item in activity_data}
    
    # Build grid of all dates in the date range
    activity_grid = []
    current_date = start_date
    while current_date <= end_date:
        count = activity_dict.get(str(current_date), 0)
        activity_grid.append({
            'date': str(current_date),
            'count': count,
            'day_of_week': current_date.weekday()  # 0=Monday, 6=Sunday
        })
        current_date += timedelta(days=1)
    
    # Build weeks and month labels
    weeks = []
    current_week = []
    month_labels = []
    week_index = 0
    current_month = None
    
    # Adjust first day to start_date's day of week (convert to 0=Sunday)
    first_day_of_week = (activity_grid[0]['day_of_week'] + 1) % 7  # Convert Mon=0 to Sun=0
    
    # Add empty cells for the first week to align with Sunday
    for i in range(first_day_of_week):
        current_week.append({'date': None, 'count': 0, 'level': 0, 'title': None})
    
    # Process each day
    for index, day_data in enumerate(activity_grid):
        date_obj = datetime.strptime(day_data['date'], '%Y-%m-%d').date()
        day_of_week = (day_data['day_of_week'] + 1) % 7  # Convert to 0=Sunday
        count = day_data['count']
        month = date_obj.month
        
        # Track month changes for labels (on Sundays)
        if day_of_week == 0 and month != current_month:
            month_labels.append({
                'week_index': week_index,
                'offset': week_index * 14 - 14,  # 11px width + 3px gap
                'label': month_abbr[month]
            })
            current_month = month
        
        # Determine color level (0-4) based on bookmark count
        level = 0
        if count > 0:
            level = 1
        if count >= 3:
            level = 2
        if count >= 5:
            level = 3
        if count >= 8:
            level = 4
        
        title = '{}: {} bookmark{}'.format(
            day_data['date'],
            count,
            's' if count != 1 else ''
        )
        
        current_week.append({
            'date': day_data['date'],  # Always include date for real days
            'count': count,
            'level': level,
            'title': title,
            'clickable': count > 0  # Only days with bookmarks are clickable
        })
        
        # Start new week on Saturday (day 6) or at end of data
        if day_of_week == 6 or index == len(activity_grid) - 1:
            weeks.append(current_week)
            current_week = []
            week_index += 1
    
    return {
        'weeks': weeks,
        'month_labels': month_labels
    }
