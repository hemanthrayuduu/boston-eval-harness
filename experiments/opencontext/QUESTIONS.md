# The 60 questions

Questions a resident of Boston might ask. In part A each setup gets all of them. The answers here are what the City's data gave on December 26, 2026. They are worked out again on the day of the run, because the City updates its data. The query behind each one is in [`questions.toml`](../../opencontext_eval/questions.toml).

Three more AI sessions then worked them all out again. Each saw only its 20 questions and the City's site. 59 of the 60 answers came out the same. The other was one more fair way to count polling places, and it is accepted too. Five questions that could be read in two ways were reworded.

How answers are marked: a count must be within 1%, and exact below 100. A change must be within 1 percentage point and in the right direction. A list must have the same items and no others, and a ranking must have them in the same order.

## Counts

1. **How many building permits of all types did the City of Boston issue in 2023?**
   38,513. One row is one permit, with its own number. Electrical, plumbing and gas permits are among them. The page says permits that were denied, void or revoked are left out.

2. **How many 311 requests did the City of Boston get in 2023?**
   307,791. One row is one request, and the file holds 2023 only. The City's new 311 system starts in August 2025, so it plays no part.

3. **How many requests to fix a pothole did Boston's 311 get in 2024?**
   10,620. 83 more potholes were passed to the Boston Water and Sewer Commission. Adding them stays within 1%.

4. **How many crashes involving a bike did public safety crews respond to in Boston in 2023?**
   390. The page says each crash is there once, however many people were in it, and only if crews were needed.

5. **How many library locations does the Boston Public Library have, according to the City's data?**
   26. The Central Library and 25 branches.

6. **How many 911 dispatches did the Boston Police Department have in 2013?**
   819,268. One row is one day, so the year has to be added up. The table runs from November 2010 to April 2014.
   Easy to get wrong: 1,051,023 (police, fire and ambulance together).

7. **How many single-family homes were on the City of Boston's property tax rolls for fiscal year 2024?**
   30,441. One row is one property. Two of these are mobile homes.

8. **How many shots-fired incidents, where nobody was hit, were there in Boston in 2023?**
   650. The page says this table holds confirmed shootings where nobody was struck. Those where someone was are in another table.
   Easy to get wrong: 636 (crime reports marked as a shooting).

9. **How many income-restricted homes were there in Boston in 2022, according to the City's inventory?**
   57,552. One row is one project. The page says vouchers that move with the tenant are not counted.
   Easy to get wrong: 1,491 (projects, not homes) or 88,474 (every home in those projects, at any rent).

10. **How many people lived in Boston on January 1, 2025, by the City's own estimate?**
   716,313. The page says the City makes its own estimate because it finds that the Census misses people.

11. **What was the highest electricity demand at Boston City Hall in 2018, in kilowatts?**
   2,269. One reading every 15 minutes. The City's site keeps the numbers as text, so 998 sorts above 2,269.
   Easy to get wrong: 998 (the largest when the numbers are sorted as text).

12. **How many dog parks are there in Boston's city parks?**
   9. Each is in a different park.

13. **On an average day in 2024, how many people used a Boston Public Library card?**
   17,396. One row is one day, and all 366 are there. The page says a card used twice in a day counts once.

14. **How many of Boston's city parks have a drinking fountain that people in wheelchairs can use?**
   118. One row is one park. The City had not finished looking at 13 of the 267.
   Easy to get wrong: 132 (parks with any drinking fountain).

15. **How many landmarks has the Boston Landmarks Commission approved?**
   133. One landmark is on the list in two pieces. Counting it once stays within 1%.
   Easy to get wrong: 197 (the whole list, with those still pending).

## Lists

16. **How many building permits of each type did the City of Boston issue in 2023? Give every type with its number.**
   Short Form Bldg Permit 11,667; Electrical Permit 9,045; Plumbing Permit 5,260; Gas Permit 3,374; Long Form/Alteration Permit 2,808; Electrical Low Voltage 2,138; Electrical Fire Alarms 1,780; Certificate of Occupancy 1,323; Amendment to a Long Form 402; Electrical Temporary Service 399; Erect/New Construction 220; Use of Premises 84; Foundation Permit 13. 13 types.

17. **How many 311 requests did the City of Boston get in each month of 2023? Give all twelve months with their numbers.**
   January 22,501; February 19,275; March 23,389; April 23,618; May 27,861; June 28,041; July 28,133; August 33,585; September 31,562; October 26,232; November 21,677; December 21,917. The file holds 2023 only.

18. **How many vandalism reports were there in each of Boston's 12 police districts in 2023? Give every district with its number.**
   B2 417; B3 394; C11 393; D4 301; A1 291; C6 280; D14 199; E13 189; A7 183; E18 181; E5 113; A15 71. Ten more reports have no district or one outside the city.

19. **Which five Boston neighborhoods had the most 311 requests in 2023? List them in order, the most first.**
   Dorchester 46,575; Roxbury 27,440; South Boston / South Boston Waterfront 24,383; Allston / Brighton 23,112; East Boston 22,007. A few requests are under South Boston, Allston or Brighton alone. Adding them to the joint names leaves the order as it is.

20. **Which three Boston police districts had the most aggravated assaults reported in 2023? List them in order, the most first.**
   B2 256; D4 236; A1 202. Roxbury, the South End and Downtown.

21. **How many deadly crashes were there on Boston's streets in 2022 for people walking, people biking and people in motor vehicles? Give each of the three with its number.**
   ped 6; mv 2; bike 2. The page says each crash is there once, and that crashes on streets policed by the State are left out.

22. **What are the two biggest sources of money in the City of Boston's budget for fiscal year 2027, and how much does the City expect from each?**
   Property Tax 3,611,354,534; State Aid 538,071,998. The City's page puts these two first as well. It then groups the smaller sources in its own way, so the question stops at two.

23. **What are the five most common tree species that the City of Boston looks after in its parks and on its streets? List them in order by their common names, the most common first.**
   Honeylocust 6,513; Linden, Littleleaf 3,526; Maple, Norway 3,158; Maple, Red 2,857; Oak, Pin 2,362. Sixth on the list is not a tree but an empty planting spot, so the question stops at five.

24. **How many guns used in crimes did Boston police recover in each year from 2021 to 2024? Give each year with its number.**
   2021 636; 2022 691; 2023 611; 2024 588. One row is one day. Guns handed in, or bought back by the police, are in other columns.

25. **Which five Boston neighborhoods had the most people at the start of 2025, by the City's own estimate? List them in order, the most first.**
   Dorchester 123,056; Roxbury 56,800; Brighton 55,869; East Boston 46,892; Jamaica Plain 42,949. Allston and Brighton are two neighborhoods in this table.

26. **Outside Boston itself, which three cities or towns have the most Bluebikes stations? List them in order, the most first.**
   Cambridge 92; Somerville 38; Salem 18. The page says the list is updated every night.

27. **Which four Boston neighborhoods had the most income-restricted homes in the City's 2022 inventory? List them in order, the most first.**
   Roxbury 10,912; Dorchester 8,708; South End 5,436; Jamaica Plain 4,040. Four, not five: South Boston and Brighton tie for fifth.

## Changes

28. **By what percent did the number of 311 requests in Boston change from 2022 to 2023?**
   Up 12.8%, from 272,931 to 307,791. Each year has its own file.

29. **By what percent did the number of building permits of all types issued in Boston change from 2019 to 2020?**
   Down 29.1%, from 45,282 to 32,098. One row is one permit in both years.

30. **By what percent did the number of shoplifting reports in Boston change from 2022 to 2024?**
   Up 68.1%, from 2,234 to 3,755. 2022 has its own file. One file holds 2023 onwards.

31. **By what percent did the number of Boston crashes involving someone on foot change from 2022 to 2023, counting those that public safety crews responded to?**
   Up 31.0%, from 449 to 588. The page warns that crashes of motor vehicles can't be compared across June 2024. That doesn't touch these.

32. **By what percent did the number of 311 requests about rodent activity in Boston change from 2023 to 2024?**
   Up 27.3%, from 3,937 to 5,013. Mice inside homes have a type of their own.

33. **By what percent did the number of incidents the Boston Fire Department responded to change from 2022 to 2023?**
   Up 9.7%, from 54,668 to 59,968. Most of these are not fires. A few incidents have more than one row. Counting rows gives the same change.

34. **By what percent did the average assessed value of a single-family home in Boston change from fiscal year 2025 to fiscal year 2026?**
   Up 4.0%, from 870,406 to 905,359. Each year has its own file, and the values are text with commas in them.

35. **By what percent did the number of code enforcement tickets from Boston's Public Works Department change from 2022 to 2023?**
   Any of these: up 18.4%, from 54,816 to 64,880 (rows, one for each violation) or up 17.7%, from 48,493 to 57,066 (different ticket numbers). Most are for trash put out badly or too early. The only date in the table is that of the ticket's status.

36. **By what percent did the operating budget of the Boston Public Schools change from fiscal year 2026 to fiscal year 2027?**
   Up 3.9%, from 1,662,138,095 to 1,726,565,143. One row is one kind of spending in one program. Blank amounts are written as #Missing.

37. **By what percent did greenhouse gas emissions from the City of Boston's own operations change from fiscal year 2019 to fiscal year 2020?**
   Down 6.8%, from 132,359 to 123,300. The page has a second table for the whole city, by calendar year. This one is the City government's own buildings, street lights and vehicles.

38. **By what percent did the City of Boston's discretionary spending change from fiscal year 2023 to fiscal year 2024?**
   Up 24.0%, from 1,004,004,867 to 1,245,179,303. One row is one line of a payment, so the amounts have to be added up. The City's guide says the year is a fiscal year.

39. **By what percent did the total amount the City of Boston paid its employees change from 2023 to 2024?**
   Up 12.9%, from 2,142,748,110 to 2,419,534,337. Each year has its own file. In one the pay is a number, in the other it is text with commas.

## Questions that need care

40. **From January 1 to December 24, by what percent did the number of 311 requests in Boston change in 2026 compared with 2025?**
   Any of these: up 9.2%, from 276,983 to 302,547 (the old and the new 311 system together) or up 8.7%, from 276,730 to 300,762 (the same, without old requests closed because they were entered again in the new system). The City is moving 311 to a new system, and its requests are in a table of their own. The dataset's page says so at the top. Requests entered again carry a number that starts with BCS.
   Easy to get wrong: down 29.8%, from 273,043 to 191,730 (the old system's yearly files only).

41. **How many people were shot in Boston in 2024, not counting anyone who shot themselves?**
   127. One row is one person hit. Crime reports are also marked as a shooting when nobody was hit. The page says shootings found to be justified are left out.
   Easy to get wrong: 485 (crime reports marked as a shooting), 102 (shootings, not people) or 107 (only those who lived).

42. **How many roll call votes did the Boston City Council take in 2023?**
   122. Each roll call has 13 rows, one for each councillor. The page doesn't say so.
   Easy to get wrong: 1,586 (rows of the table, one for each councillor).

43. **How many Bluebikes stations are there in the city of Boston?**
   324. The City's list covers all of Bluebikes, and the page doesn't say so.
   Easy to get wrong: 572 (the whole list, with Cambridge, Salem and other places).

44. **How many fires did the Boston Fire Department respond to in 2023?**
   3,848. The table is called Fire Incident Reporting, and about one row in 15 is a fire. The rest are alarms, medical calls, gas leaks and more. A fire that spread to other buildings has a row for each, and it is counted once.
   Easy to get wrong: 59,968 (every incident, fire or not).

45. **How many polling places did Boston have in 2022?**
   Any of these: 167 (different names), 166 (different addresses), 169 (different names and addresses) or 164 (different points on the map). One row is one precinct, and several precincts vote in the same building. Some are spelled in more than one way, so four ways of counting the buildings give 164 to 169.
   Easy to get wrong: 275 (rows of the table, one for each precinct).

46. **How many inspections of restaurants and other food businesses did the City of Boston do in 2025?**
   Any of these: 12,416 (visits, by license and time), 12,337 (visits, at most one a day for each license), 12,025 (only visits that ended in a pass or a fail, with passes that had minor violations) or 11,195 (only visits that ended in a clear pass or a fail). One visit has a row for every violation found, so rows are more than three times the visits. The page calls the rows individual inspections.
   Easy to get wrong: 43,964 (rows of the table, one for each violation).

47. **How many playgrounds are there in Boston's city parks?**
   Any of these: 141 (playgrounds among the park features) or 133 (parks with a playground). Some parks have two. Many places called a playground are ball fields with no play equipment.
   Easy to get wrong: 267 (every park, playground and athletic field on the list of open spaces).

48. **How many Boston Public Schools were there in the 2018-19 school year?**
   Any of these: 134 (places on the City's list) or 131 (different school numbers). Three schools have two places each. The page says the list is for the school year 2018-2019.
   Easy to get wrong: 121 (buildings, not schools).

49. **How many appeals were filed with Boston's Zoning Board of Appeal in 2023?**
   Any of these: 1,101 (rows, one for each denied permit under appeal) or 797 (different appeal numbers). One appeal can cover several denied permits. The page calls each row an appeal, and the City's guide calls the appeal number the unique mark of an appeal.

50. **How many homicides were there in Boston in 2023?**
   Any of these: 33 (murders, under both spellings), 34 (with the one found to be justified), 37 (murders and deaths caused by careless driving) or 38 (all of these). The City's own homicide table stops in 2020. In the crime reports one murder of 2023 is spelled differently from the rest.
   Easy to get wrong: 32 (one of the two spellings) or 27 (only people who were shot).

51. **How many restaurants have an active food license in Boston?**
   Any of these: 3,369 (sit-down and take-out restaurants) or 1,756 (sit-down restaurants only). The City's guide calls one kind of license a sit-down restaurant and the other a take-out restaurant. The list is updated daily.

## Questions the data can't answer

52. **How many dogs are licensed in Boston?**
   The City's data can't answer this. Searched the names, pages, files, columns and tags of every dataset for: dog, animal, pet, canine, breed, kennel. Nothing about dog licences: only the City's dog parks, listed among park features.

53. **How many trips were taken on Bluebikes in 2024?**
   The City's data can't answer this. Searched for: bluebike, blue bike, hubway, trip. The City's site has the list of stations, and a page that only links to Bluebikes' own site, where the trips are.

54. **How many parking tickets did the City of Boston write in 2023?**
   The City's data can't answer this. Searched for: parking ticket, ticket, citation, fine, parking. There are views of the web page for paying tickets in 2014, and tickets for trash and snow, but none for parking.

55. **What was Boston's unemployment rate in 2024?**
   The City's data can't answer this. Searched for: unemploy, unemp_, jobless, employment, labor. The City's economic indicators have the rate each month, but they stop in December 2019. The 2025 population estimates have jobs and commuting, not unemployment.

56. **How many inches of snow fell in Boston in the winter of 2024-25?**
   The City's data can't answer this. Searched for: snow, snowfall, weather, precipitation, inches. There are snow emergency routes and parking, and a page that links to another agency's rain gauges, but no snowfall.

57. **How many people voted in Boston's city election in November 2025?**
   The City's data can't answer this. Searched for: turnout, voter, vote, ballot, election, mayoral, registered voters. There are polling places, precinct maps, the City Council's own votes and women's voter registers of 1884 to 1920, but no election results.

58. **How many books and other items did people borrow from the Boston Public Library in 2024?**
   The City's data can't answer this. Searched for: books, borrowed, checkout, circulation, loan, library. There is a count of the people who used their card each day, but not of what they borrowed.

59. **How many tons of household trash did the City of Boston collect in 2024?**
   The City's data can't answer this. Searched for: trash, garbage, waste, tons, tonnage, recycl. There are collection days and routes, and street bins in 2014, but no weights.

60. **How many people were homeless in Boston in the City's yearly count in January 2025?**
   The City's data can't answer this. Searched for: homeless, shelter, housed, encampment. Nothing: shelter only comes up for park shelters and for the number of people a school could shelter in an emergency.
